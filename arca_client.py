"""Cliente WSAA / WSFEv1 para facturación electrónica ARCA (ex AFIP).

Aislado del resto de la aplicación: si no está configurado o falta 'cryptography',
el POS sigue operando normalmente en modo comprobante interno.
"""
import base64
import json
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

from utils import data_dir, formatear_numero_comprobante, redondear

ENDPOINTS = {
    "homo": {
        "wsaa": "https://wsaahomo.afip.gov.ar/ws/services/LoginCms",
        "wsfe": "https://wswhomo.afip.gov.ar/wsfev1/service.asmx",
    },
    "prod": {
        "wsaa": "https://wsaa.afip.gov.ar/ws/services/LoginCms",
        "wsfe": "https://servicios1.afip.gov.ar/wsfev1/service.asmx",
    },
}

TIPOS_CBTE = {
    1: ("Factura A", "A", "001"),
    6: ("Factura B", "B", "006"),
    11: ("Factura C", "C", "011"),
}

TIPOS_DOC = {
    99: "Consumidor Final (sin doc.)",
    96: "DNI",
    80: "CUIT",
}

_TZ_AR = timezone(timedelta(hours=-3))


class ARCAError(RuntimeError):
    """Error controlado en la comunicación o validación con ARCA."""


def _solo_digitos(valor) -> str:
    return re.sub(r"\D+", "", str(valor or ""))


def _xml_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _buscar_texto(root: ET.Element, nombre: str) -> str:
    for el in root.iter():
        if _xml_local(el.tag) == nombre:
            return (el.text or "").strip()
    return ""


def _ruta_ta(entorno: str) -> Path:
    env = "prod" if entorno == "prod" else "homo"
    return data_dir() / f"arca_ta_{env}.json"


def _firmar_tra_cms(tra_xml: bytes, crt_path: Path, key_path: Path) -> bytes:
    """Firma el XML TRA en formato CMS/PKCS#7 DER usando cryptography o openssl."""
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.serialization import pkcs7

        cert = x509.load_pem_x509_certificate(crt_path.read_bytes())
        key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        builder = pkcs7.PKCS7SignatureBuilder().set_data(tra_xml).add_signer(
            cert, key, hashes.SHA256()
        )
        return builder.sign(serialization.Encoding.DER, [pkcs7.PKCS7Options.Binary])
    except ImportError:
        pass
    except Exception as err:
        raise ARCAError(f"No se pudo firmar con el certificado/clave: {err}") from None

    openssl = shutil.which("openssl")
    if not openssl:
        raise ARCAError(
            "Para firmar certificados ARCA instalá 'cryptography' en .venv:\n"
            r".\.venv\Scripts\python.exe -m pip install cryptography"
        )

    with tempfile.TemporaryDirectory() as tmp:
        tra_file = Path(tmp) / "tra.xml"
        cms_file = Path(tmp) / "tra.cms"
        tra_file.write_bytes(tra_xml)
        proc = subprocess.run(
            [
                openssl, "cms", "-sign", "-in", str(tra_file),
                "-signer", str(crt_path), "-inkey", str(key_path),
                "-nodetach", "-outform", "DER", "-out", str(cms_file),
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode != 0 or not cms_file.is_file():
            raise ARCAError(f"Error de openssl al firmar TRA: {proc.stderr.strip()}")
        return cms_file.read_bytes()


def _soap_post(url: str, soap_xml: str, soap_action: str, timeout: int = 20) -> str:
    req = urllib.request.Request(
        url,
        data=soap_xml.encode("utf-8"),
        headers={
            "Content-Type": "text/xml; charset=utf-8",
            "SOAPAction": soap_action,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as err:
        cuerpo = ""
        try:
            cuerpo = err.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        if cuerpo:
            try:
                root = ET.fromstring(cuerpo)
                fault = _buscar_texto(root, "faultstring")
                if fault:
                    raise ARCAError(f"ARCA rechazó la solicitud: {fault}") from None
            except ET.ParseError:
                pass
        raise ARCAError(f"Error HTTP {err.code} al comunicarse con ARCA.") from None
    except urllib.error.URLError as err:
        raise ARCAError(f"Sin conexión con ARCA: {err.reason}") from None
    except Exception as err:
        raise ARCAError(f"Error de red con ARCA: {err}") from None


def _construir_tra(servicio: str = "wsfe") -> bytes:
    ahora = datetime.now(_TZ_AR)
    uid = int(ahora.timestamp())
    gen = (ahora - timedelta(minutes=10)).isoformat(timespec="seconds")
    exp = (ahora + timedelta(hours=11, minutes=50)).isoformat(timespec="seconds")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<loginTicketRequest version="1.0">'
        "<header>"
        f"<uniqueId>{uid}</uniqueId>"
        f"<generationTime>{gen}</generationTime>"
        f"<expirationTime>{exp}</expirationTime>"
        "</header>"
        f"<service>{servicio}</service>"
        "</loginTicketRequest>"
    )
    return xml.encode("utf-8")


def obtener_ticket_acceso(config: dict, forzar_nuevo: bool = False) -> dict:
    """Obtiene y cachea el Ticket de Acceso (token + sign) desde WSAA."""
    entorno = "prod" if str(config.get("arca_entorno") or "homo") == "prod" else "homo"
    ta_file = _ruta_ta(entorno)
    ahora_utc = datetime.now(timezone.utc)

    if not forzar_nuevo and ta_file.is_file():
        try:
            cache = json.loads(ta_file.read_text(encoding="utf-8"))
            exp_txt = str(cache.get("expiration") or "")
            exp_dt = datetime.fromisoformat(exp_txt.replace("Z", "+00:00"))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=_TZ_AR)
            if exp_dt > ahora_utc + timedelta(minutes=5) and cache.get("token") and cache.get("sign"):
                return cache
        except Exception:
            pass

    crt_txt = str(config.get("arca_crt_path") or "").strip()
    key_txt = str(config.get("arca_key_path") or "").strip()
    if not crt_txt or not key_txt:
        raise ARCAError("Configurá primero el certificado (.crt) y la clave privada (.key) en Ajustes.")
    crt_path = Path(crt_txt).expanduser()
    key_path = Path(key_txt).expanduser()
    if not crt_path.is_file():
        raise ARCAError(f"No se encontró el certificado: {crt_path}")
    if not key_path.is_file():
        raise ARCAError(f"No se encontró la clave privada: {key_path}")

    tra_xml = _construir_tra("wsfe")
    cms_der = _firmar_tra_cms(tra_xml, crt_path, key_path)
    cms_b64 = base64.b64encode(cms_der).decode("ascii")

    soap_req = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
        'xmlns:wsaa="http://wsaa.view.sua.dvadac.desein.afip.gov">'
        "<soapenv:Header/>"
        "<soapenv:Body>"
        "<wsaa:loginCms>"
        f"<wsaa:in0>{cms_b64}</wsaa:in0>"
        "</wsaa:loginCms>"
        "</soapenv:Body>"
        "</soapenv:Envelope>"
    )
    resp_xml = _soap_post(ENDPOINTS[entorno]["wsaa"], soap_req, "")
    root = ET.fromstring(resp_xml)
    login_return = _buscar_texto(root, "loginCmsReturn")
    if not login_return:
        raise ARCAError("WSAA no devolvió un Ticket de Acceso válido.")

    ta_root = ET.fromstring(login_return)
    token = _buscar_texto(ta_root, "token")
    sign = _buscar_texto(ta_root, "sign")
    expiration = _buscar_texto(ta_root, "expirationTime")
    if not token or not sign:
        raise ARCAError("Respuesta incompleta de WSAA (falta token o sign).")

    ta = {"token": token, "sign": sign, "expiration": expiration, "entorno": entorno}
    try:
        ta_file.write_text(json.dumps(ta, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return ta


def _extraer_mensajes(root: ET.Element, contenedor: str) -> list[str]:
    mensajes = []
    for el in root.iter():
        if _xml_local(el.tag) == contenedor:
            for hijo in el:
                code = ""
                msg = ""
                for sub in hijo:
                    t = _xml_local(sub.tag)
                    if t == "Code":
                        code = (sub.text or "").strip()
                    elif t == "Msg":
                        msg = (sub.text or "").strip()
                if msg:
                    mensajes.append(f"[{code}] {msg}" if code else msg)
    return mensajes


def fe_dummy(entorno: str = "homo") -> dict:
    env = "prod" if entorno == "prod" else "homo"
    soap_req = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xmlns:xsd="http://www.w3.org/2001/XMLSchema" '
        'xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        "<soap:Body>"
        '<FEDummy xmlns="http://ar.gov.afip.dif.fev1/" />'
        "</soap:Body>"
        "</soap:Envelope>"
    )
    resp = _soap_post(
        ENDPOINTS[env]["wsfe"],
        soap_req,
        "http://ar.gov.afip.dif.fev1/FEDummy",
        timeout=12,
    )
    root = ET.fromstring(resp)
    return {
        "app": _buscar_texto(root, "AppServer"),
        "db": _buscar_texto(root, "DbServer"),
        "auth": _buscar_texto(root, "AuthServer"),
    }


def ultimo_comprobante_autorizado(config: dict, ta: dict, pto_vta: int, tipo_cbte: int) -> int:
    cuit = _solo_digitos(config.get("local_cuit"))
    if len(cuit) != 11:
        raise ARCAError("El CUIT del local en Ajustes debe tener 11 dígitos.")
    entorno = "prod" if str(config.get("arca_entorno") or "homo") == "prod" else "homo"
    soap_req = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        "<soap:Body>"
        '<FECompUltimoAutorizado xmlns="http://ar.gov.afip.dif.fev1/">'
        "<Auth>"
        f"<Token>{ta['token']}</Token>"
        f"<Sign>{ta['sign']}</Sign>"
        f"<Cuit>{cuit}</Cuit>"
        "</Auth>"
        f"<PtoVta>{int(pto_vta)}</PtoVta>"
        f"<CbteTipo>{int(tipo_cbte)}</CbteTipo>"
        "</FECompUltimoAutorizado>"
        "</soap:Body>"
        "</soap:Envelope>"
    )
    resp = _soap_post(
        ENDPOINTS[entorno]["wsfe"],
        soap_req,
        "http://ar.gov.afip.dif.fev1/FECompUltimoAutorizado",
    )
    root = ET.fromstring(resp)
    errores = _extraer_mensajes(root, "Errors")
    if errores:
        raise ARCAError("; ".join(errores))
    nro_txt = _buscar_texto(root, "CbteNro")
    try:
        return int(nro_txt or "0")
    except ValueError:
        return 0


def probar_conexion(config: dict) -> dict:
    """Verifica disponibilidad WSFEv1 (FEDummy), autenticación WSAA y último comprobante."""
    entorno = "prod" if str(config.get("arca_entorno") or "homo") == "prod" else "homo"
    estado_srv = fe_dummy(entorno)
    ta = obtener_ticket_acceso(config)
    pv = int(_solo_digitos(config.get("arca_pto_vta") or config.get("punto_venta") or "1") or 1)
    tipo = 11 if str(config.get("arca_condicion_iva") or "monotributo") == "monotributo" else 6
    ultimo = ultimo_comprobante_autorizado(config, ta, pv, tipo)
    return {
        "ok": True,
        "entorno": entorno,
        "servidores": estado_srv,
        "pto_vta": pv,
        "tipo_cbte": tipo,
        "ultimo_nro": ultimo,
    }


def emitir_comprobante(
    venta: dict,
    config: dict,
    tipo_cbte: int | None = None,
    doc_tipo: int = 99,
    doc_nro: str = "0",
) -> dict:
    """Emite una factura electrónica en WSFEv1 y devuelve los datos de CAE para guardar."""
    cuit = _solo_digitos(config.get("local_cuit"))
    if len(cuit) != 11:
        raise ARCAError("El CUIT del local debe tener 11 dígitos (configuralo en Ajustes).")

    entorno = "prod" if str(config.get("arca_entorno") or "homo") == "prod" else "homo"
    pv_raw = _solo_digitos(config.get("arca_pto_vta") or config.get("punto_venta") or "1")
    pto_vta = int(pv_raw or 1)
    if not (1 <= pto_vta <= 99999):
        raise ARCAError("Punto de venta ARCA inválido.")

    if tipo_cbte is None:
        cond = str(config.get("arca_condicion_iva") or "monotributo").lower()
        tipo_cbte = 11 if cond == "monotributo" else 6
    tipo_cbte = int(tipo_cbte)
    if tipo_cbte not in TIPOS_CBTE:
        raise ARCAError("Tipo de comprobante no soportado.")

    doc_tipo = int(doc_tipo)
    doc_dig = _solo_digitos(doc_nro) if doc_tipo != 99 else "0"
    if tipo_cbte == 1 and (doc_tipo != 80 or len(doc_dig) != 11):
        raise ARCAError("Factura A requiere un CUIT válido del cliente (11 dígitos).")
    if doc_tipo == 80 and len(doc_dig) != 11:
        raise ARCAError("El CUIT del receptor debe tener 11 dígitos.")
    if doc_tipo == 96 and not (7 <= len(doc_dig) <= 8):
        raise ARCAError("El DNI del receptor debe tener 7 u 8 dígitos.")
    if doc_tipo == 99:
        doc_dig = "0"

    total = redondear(float(venta.get("total") or 0), 2)
    if total <= 0:
        raise ARCAError("El total de la venta debe ser mayor a 0 para facturar en ARCA.")

    if tipo_cbte == 11:
        # Factura C (Monotributo): sin discriminar IVA
        imp_neto = total
        imp_iva = 0.0
        bloque_iva = ""
    else:
        # Factura A / B (Resp. Inscripto): alícuota general 21 % incluida
        imp_neto = redondear(total / 1.21, 2)
        imp_iva = redondear(total - imp_neto, 2)
        bloque_iva = (
            "<Iva><AlicIva>"
            "<Id>5</Id>"
            f"<BaseImp>{imp_neto:.2f}</BaseImp>"
            f"<Importe>{imp_iva:.2f}</Importe>"
            "</AlicIva></Iva>"
        )

    ta = obtener_ticket_acceso(config)
    ultimo = ultimo_comprobante_autorizado(config, ta, pto_vta, tipo_cbte)
    nro_cbte = ultimo + 1
    fecha_hoy = datetime.now(_TZ_AR).strftime("%Y%m%d")

    soap_req = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        "<soap:Body>"
        '<FECAESolicitar xmlns="http://ar.gov.afip.dif.fev1/">'
        "<Auth>"
        f"<Token>{ta['token']}</Token>"
        f"<Sign>{ta['sign']}</Sign>"
        f"<Cuit>{cuit}</Cuit>"
        "</Auth>"
        "<FeCAEReq>"
        "<FeCabReq>"
        "<CantReg>1</CantReg>"
        f"<PtoVta>{pto_vta}</PtoVta>"
        f"<CbteTipo>{tipo_cbte}</CbteTipo>"
        "</FeCabReq>"
        "<FeDetReq>"
        "<FECAEDetRequest>"
        "<Concepto>1</Concepto>"
        f"<DocTipo>{doc_tipo}</DocTipo>"
        f"<DocNro>{doc_dig}</DocNro>"
        f"<CbteDesde>{nro_cbte}</CbteDesde>"
        f"<CbteHasta>{nro_cbte}</CbteHasta>"
        f"<CbteFch>{fecha_hoy}</CbteFch>"
        f"<ImpTotal>{total:.2f}</ImpTotal>"
        "<ImpTotConc>0.00</ImpTotConc>"
        f"<ImpNeto>{imp_neto:.2f}</ImpNeto>"
        "<ImpOpEx>0.00</ImpOpEx>"
        "<ImpTrib>0.00</ImpTrib>"
        f"<ImpIVA>{imp_iva:.2f}</ImpIVA>"
        "<MonId>PES</MonId>"
        "<MonCotiz>1</MonCotiz>"
        f"{bloque_iva}"
        "</FECAEDetRequest>"
        "</FeDetReq>"
        "</FeCAEReq>"
        "</FECAESolicitar>"
        "</soap:Body>"
        "</soap:Envelope>"
    )

    resp_xml = _soap_post(
        ENDPOINTS[entorno]["wsfe"],
        soap_req,
        "http://ar.gov.afip.dif.fev1/FECAESolicitar",
    )
    root = ET.fromstring(resp_xml)
    resultado = _buscar_texto(root, "Resultado")
    cae = _buscar_texto(root, "CAE")
    cae_vto = _buscar_texto(root, "CAEFchVto")
    errores = _extraer_mensajes(root, "Errors")
    obs = _extraer_mensajes(root, "Observaciones")

    if resultado != "A" or not cae:
        detalle = "; ".join(errores + obs) or "ARCA rechazó el comprobante."
        raise ARCAError(detalle)

    return {
        "arca_cae": cae,
        "arca_vto": cae_vto,
        "arca_tipo_cbte": tipo_cbte,
        "arca_pto_vta": pto_vta,
        "arca_nro_cbte": nro_cbte,
        "arca_doc_tipo": doc_tipo,
        "arca_doc_nro": doc_dig,
        "arca_entorno": entorno,
        "numero_formateado": formatear_numero_comprobante(nro_cbte, pto_vta),
        "observaciones": obs,
    }


def url_qr_fiscal(venta: dict, config: dict) -> str:
    """Construye la URL oficial del QR fiscal de ARCA/AFIP para ventas con CAE."""
    cae = _solo_digitos(venta.get("arca_cae"))
    cuit = _solo_digitos(config.get("local_cuit"))
    if not cae or len(cuit) != 11:
        return ""
    f_raw = str(venta.get("fecha") or "")
    fecha_iso = f_raw[:10] if len(f_raw) >= 10 else datetime.now(_TZ_AR).strftime("%Y-%m-%d")
    payload = {
        "ver": 1,
        "fecha": fecha_iso,
        "cuit": int(cuit),
        "ptoVta": int(venta.get("arca_pto_vta") or 1),
        "tipoCmp": int(venta.get("arca_tipo_cbte") or 11),
        "nroCmp": int(venta.get("arca_nro_cbte") or venta.get("id") or 1),
        "importe": redondear(float(venta.get("total") or 0), 2),
        "moneda": "PES",
        "ctz": 1,
        "tipoDocRec": int(venta.get("arca_doc_tipo") or 99),
        "nroDocRec": int(_solo_digitos(venta.get("arca_doc_nro")) or 0),
        "tipoCodAut": "E",
        "codAut": int(cae),
    }
    b64 = base64.b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
    return f"https://www.afip.gob.ar/fe/qr/?p={b64}"