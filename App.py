# -*- coding: utf-8 -*-
"""
Created on Tue Mar 10 12:20:44 2026

@author: ADMIN
"""

import streamlit as st
import pandas as pd
from streamlit_gsheets import GSheetsConnection
from lxml import etree
import io
import re
import zipfile  
from datetime import datetime, timedelta
from fpdf import FPDF 
from zeep import Client 
from streamlit_javascript import st_javascript

# --- CONFIGURACIÓN DE PÁGINA ---
st.set_page_config(page_title="Herramientas Contables Pro", layout="wide")

# --- FUNCIONES DE APOYO ---
def es_rfc_valido(rfc):
    if not rfc or rfc == "N/A": return False
    patron = r'^([A-ZÑ&]{3,4}) ?(\d{2}[0-1]\d[0-3]\d) ?([A-Z\d]{2}[A-Z\d])$'
    return bool(re.match(patron, rfc.upper()))

def validar_sat(rfc_emisor, rfc_receptor, total, uuid):
    try:
        url = "https://consultaqr.facturaelectronica.sat.gob.mx/ConsultaCFDIService.svc?wsdl"
        client = Client(url)
        expresion = f"re={rfc_emisor}&rr={rfc_receptor}&tt={total:.2f}&id={uuid}"
        respuesta = client.service.Consulta(expresion)
        return {
            "Estado": respuesta.Estado,
            "EsCancelable": respuesta.EsCancelable,
            "EstatusCancelacion": respuesta.EstatusCancelacion
        }
    except Exception:
        return {"Estado": "Error de Conexión", "EsCancelable": "N/A", "EstatusCancelacion": "N/A"}

def extraer_datos_xml(xml_file):
    try:
        tree = etree.parse(xml_file)
        root = tree.getroot()
        ns = {'cfdi': 'http://www.sat.gob.mx/cfd/4', 'tfd': 'http://www.sat.gob.mx/TimbreFiscalDigital'}
        
        #si no encuentra nada con CFDI 4.0, intentar con la version 3.3
        if root.get("{http://www.w3.org/2001/XMLSchema-instance}schemaLocation") and "cfdv3" in root.get("{http://www.w3.org/2001/XMLSchema-instance}schemaLocation"):
            ns['cfdi'] = 'http://www.sat.gob.mx/cfd/3'
        
        subtotal = float(root.get("SubTotal") or 0)
        total_xml = float(root.get("Total") or 0)
        
        fecha_full = root.get("Fecha", "")
        fecha_corta = fecha_full[:10] if fecha_full else ""
        
        datos = {
            "Archivo": xml_file.name,
            "Serie": root.get("Serie", ""),
            "Folio": root.get("Folio", ""),
            "Fecha": fecha_corta,
            "LugarExpedicion": root.get("LugarExpedicion", ""),
            "FormaPago": root.get("FormaPago", "99"),
            "MetodoPago": root.get("MetodoPago", "PPD"),
            "Subtotal": subtotal,
            "Total_XML": total_xml,
            "UUID": "No encontrado",
            "Conceptos": []
        }
        
        tfd = root.xpath("//tfd:TimbreFiscalDigital", namespaces=ns)
        if tfd: datos["UUID"] = tfd[0].get("UUID")
        
        emisor = root.xpath("//cfdi:Emisor", namespaces=ns)
        if emisor:
            datos["RFC_Emisor"] = emisor[0].get("Rfc", "N/A").upper()
            datos["Nombre_Emisor"] = emisor[0].get("Nombre", "N/A")
            datos["Regimen_Emisor"] = emisor[0].get("RegimenFiscal", "")
        
        receptor = root.xpath("//cfdi:Receptor", namespaces=ns)
        if receptor:
            datos["RFC_Receptor"] = receptor[0].get("Rfc", "N/A").upper()
            datos["Nombre_Receptor"] = receptor[0].get("Nombre", "N/A")
            datos["UsoCFDI"] = receptor[0].get("UsoCFDI", "")
            datos["CP_Receptor"] = receptor[0].get("DomicilioFiscalReceptor", "N/A")

        conceptos_nodos = root.xpath("//cfdi:Concepto", namespaces=ns)
        for c in conceptos_nodos:
            datos["Conceptos"].append({
                "Cantidad": c.get("Cantidad"),
                "Clave": c.get("ClaveProdServ"),
                "Unidad": c.get("ClaveUnidad"),
                "Descripcion": c.get("Descripcion"),
                "Unitario": float(c.get("ValorUnitario") or 0),
                "Importe": float(c.get("Importe") or 0)
            })
        
        datos["IVA_16"] = 0.0
        datos["IVA_8"] = 0.0
        datos["Ret_IVA"] = 0.0
        datos["Ret_ISR"] = 0.0
        
        traslados = root.xpath("//cfdi:Impuestos/cfdi:Traslados/cfdi:Traslado", namespaces=ns)
        for t in traslados:
            if t.get("Impuesto") == "002":
                imp = float(t.get("Importe") or 0)
                tasa = t.get("TasaOCuota")
                if tasa == "0.160000": datos["IVA_16"] += imp
                elif tasa == "0.080000": datos["IVA_8"] += imp

        retenciones = root.xpath("//cfdi:Impuestos/cfdi:Retenciones/cfdi:Retencion", namespaces=ns)
        for r in retenciones:
            imp_t = r.get("Impuesto")
            imp_v = float(r.get("Importe") or 0)
            if imp_t == "002": datos["Ret_IVA"] += imp_v
            elif imp_t == "001": datos["Ret_ISR"] += imp_v

        return datos
    except:
        return None

def generar_pdf_viva(datos):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Arial", "B", 14)
    pdf.cell(100, 10, "FACTURA (CFDI 4.0)", 0, 0)
    pdf.set_font("Arial", "", 8)
    pdf.cell(90, 10, f"UUID: {datos['UUID']}", 0, 1, "R")
    pdf.ln(2)
    pdf.set_fill_color(240, 240, 240)
    pdf.set_font("Arial", "B", 9)
    pdf.cell(95, 7, " EMISOR", 1, 0, "L", True)
    pdf.cell(95, 7, " RECEPTOR", 1, 1, "L", True)
    pdf.set_font("Arial", "", 8)
    pdf.cell(95, 5, f"Nombre: {datos['Nombre_Emisor']}", "LR", 0)
    pdf.cell(95, 5, f"Nombre: {datos['Nombre_Receptor']}", "LR", 1)
    pdf.cell(95, 5, f"RFC: {datos['RFC_Emisor']}", "LR", 0)
    pdf.cell(95, 5, f"RFC: {datos['RFC_Receptor']}", "LR", 1)
    pdf.cell(95, 5, f"Régimen Fiscal: {datos['Regimen_Emisor']}", "LRB", 0)
    pdf.cell(95, 5, f"Domicilio Fiscal (CP): {datos.get('CP_Receptor', 'N/A')}", "LRB", 1)
    pdf.ln(5)
    pdf.set_font("Arial", "B", 9)
    pdf.cell(190, 7, " DATOS DEL COMPROBANTE", 1, 1, "L", True)
    pdf.set_font("Arial", "", 8)
    pdf.cell(47.5, 7, f"Fecha: {datos['Fecha']}", 1, 0)
    pdf.cell(47.5, 7, f"Metodo Pago: {datos['MetodoPago']}", 1, 0)
    pdf.cell(47.5, 7, f"Forma Pago: {datos['FormaPago']}", 1, 0)
    pdf.cell(47.5, 7, f"Uso CFDI: {datos['UsoCFDI']}", 1, 1)
    pdf.ln(5)
    pdf.set_font("Arial", "B", 8)
    pdf.cell(15, 7, "Cant.", 1, 0, "C", True)
    pdf.cell(20, 7, "Clave", 1, 0, "C", True)
    pdf.cell(85, 7, "Descripción", 1, 0, "C", True)
    pdf.cell(35, 7, "Unitario", 1, 0, "C", True)
    pdf.cell(35, 7, "Importe", 1, 1, "C", True)
    pdf.set_font("Arial", "", 7)
    for c in datos["Conceptos"]:
        desc = (c['Descripcion'][:55] + '..') if len(c['Descripcion']) > 55 else c['Descripcion']
        pdf.cell(15, 6, str(c['Cantidad']), 1, 0, "C")
        pdf.cell(20, 6, str(c['Clave']), 1, 0, "C")
        pdf.cell(85, 6, desc, 1, 0, "L")
        pdf.cell(35, 6, f"${c['Unitario']:,.2f}", 1, 0, "R")
        pdf.cell(35, 6, f"${c['Importe']:,.2f}", 1, 1, "R")
    pdf.ln(5)
    pdf.set_font("Arial", "B", 9)
    pdf.set_x(130)
    pdf.cell(35, 6, "Subtotal:", 0, 0, "R")
    pdf.cell(35, 6, f"${datos['Subtotal']:,.2f}", 0, 1, "R")
    if datos['IVA_16'] > 0:
        pdf.set_x(130)
        pdf.cell(35, 6, "IVA 16%:", 0, 0, "R")
        pdf.cell(35, 6, f"${datos['IVA_16']:,.2f}", 0, 1, "R")
    if datos['Ret_IVA'] > 0:
        pdf.set_x(130)
        pdf.cell(35, 6, "Retención IVA:", 0, 0, "R")
        pdf.cell(35, 6, f"${datos['Ret_IVA']:,.2f}", 0, 1, "R")
    pdf.set_x(130)
    pdf.set_font("Arial", "B", 11)
    pdf.cell(35, 8, "TOTAL:", "T", 0, "R")
    pdf.cell(35, 8, f"${datos['Total_XML']:,.2f}", "T", 1, "R")
    pdf.ln(10)
    pdf.set_font("Arial", "I", 7)
    pdf.cell(190, 5, "Este documento es una representación impresa de un CFDI 4.0", 0, 1, "C")
    return pdf.output(dest='S').encode('latin-1', errors='ignore')

# Lógica de Persistencia (Anti-F5)
local_storage_key = "intentos_contables_pro"
intentos_browser = st_javascript(f"localStorage.getItem('{local_storage_key}');")

if "intentos_gratuitos" not in st.session_state:
    if intentos_browser is not None and intentos_browser != "" and intentos_browser != 0:
        st.session_state.intentos_gratuitos = int(intentos_browser)
    else:
        st.session_state.intentos_gratuitos = 0

# --- INICIALIZACIÓN DE VARIABLES DE SESIÓN (Al inicio del script) ---
if "es_premium" not in st.session_state:
    st.session_state.es_premium = False

if "es_admin" not in st.session_state:
    st.session_state.es_admin = False

if "clave_activa" not in st.session_state:
    st.session_state.clave_activa = ""

if "fecha_vencimiento" not in st.session_state:
    st.session_state.fecha_vencimiento = "2000-01-01" # Una fecha por defecto antigua

# Función para guardar cada intento en el navegador
def registrar_uso():
    if not st.session_state.es_premium:
        st.session_state.intentos_gratuitos += 1
        nuevo_valor = st.session_state.intentos_gratuitos
        st_javascript(f"localStorage.setItem('{local_storage_key}', '{nuevo_valor}');")

# --- BARRA LATERAL (MENÚ) ---
st.sidebar.title("🛠 Panel Contable")
opcion = st.sidebar.selectbox("Selecciona una herramienta:", ["Inicio", "XML Extractor", "Conversor XML a PDF", "Validador SAT Masivo", "Conciliador Bancario", "Mi Suscripción"])

# --- SISTEMA DE VALIDACIÓN DE SUSCRIPCIÓN ---
if "es_premium" not in st.session_state:
    st.session_state.es_premium = False
if "intentos_gratuitos" not in st.session_state:
    st.session_state.intentos_gratuitos = 0

# --- fecha caducidad suscriptor ---
if "fecha_activacion" not in st.session_state:
    st.session_state.fecha_activacion = None
if "dias_restantes" not in st.session_state:
    st.session_state.dias_restantes = 0

# --- SECCIÓN: INICIO ---
if opcion == "Inicio":
    st.header("🚀 Planes y Suscripciones")
    st.subheader("Optimiza tu flujo contable hoy mismo")
    
    # Estilos visuales
    st.markdown("""
        <style>
        .plan-card {
            padding: 25px;
            border-radius: 15px;
            border: 1px solid #e1e4e8;
            text-align: center;
            background-color: white;
            box-shadow: 0 4px 6px rgba(0,0,0,0.1);
        }
        .premium { border: 2px solid #28a745; background-color: #fafffb; }
        .price-old { text-decoration: line-through; color: #dc3545; font-size: 1.1em; }
        .price-new { color: #28a745; font-size: 2.2em; font-weight: bold; }
        .badge { background: #28a745; color: white; padding: 5px 15px; border-radius: 20px; font-size: 0.8em; font-weight: bold; }
        </style>
    """, unsafe_allow_html=True)

    col1, col2 = st.columns(2)

    with col1:
        st.markdown(f"""
            <div class="plan-card">
                <h3>Plan Freemium</h3>
                <p>Prueba limitada</p>
                <hr>
                <h2 style="margin: 20px 0;">GRATIS</h2>
                <ul style="text-align: left; font-size: 0.9em;">
                    <li>Máximo 3 XML por vida de usuario</li>
                    <li>Extracción a Excel básica</li>
                    <li>Conversión a PDF</li>
                </ul>
                <p style="color: {'red' if st.session_state.intentos_gratuitos >= 3 else '#333'}; font-weight: bold;">
                    Límite usado: {st.session_state.intentos_gratuitos} de 3 XML
                </p>
            </div>
        """, unsafe_allow_html=True)

    with col2:
        st.markdown("""
            <div class="plan-card premium">
                <span class="badge">OFERTA DE APERTURA</span>
                <h3>Plan Suscriptor PRO</h3>
                <p>Acceso total ilimitado</p>
                <hr>
                <span class="price-old">$499</span><br>
                <span class="price-new">$299 MXN</span><p>/ mes</p>
                <ul style="text-align: left; font-size: 0.9em;">
                    <li>Procesamiento masivo (800+ XML)</li>
                    <li>Validación masiva ante el SAT</li>
                    <li>Conciliador bancario avanzado</li>
                    <li>Búsqueda por RFC y márgenes</li>
                </ul>
            </div>
        """, unsafe_allow_html=True)
        
        with st.expander("💳 ADQUIRIR SUSCRIPCIÓN PRO"):
            with st.form("pago_form"):
                st.write("Completa tus datos para recibir tu clave activa por 1 mes:")
                nombre = st.text_input("Nombre completo")
                correo = st.text_input("Correo electrónico")
                st.info("Al dar clic, serás llevado a Mercado Pago. Al confirmar tu pago, usaremos tu correo para enviarte la clave.")
                
                submit = st.form_submit_button("Ir a pagar $299")
                if submit:
                    if nombre and correo:
                        print(f"NOTIFICACIÓN DE VENTA: {nombre} ({correo}) ha iniciado el proceso de pago.")
                        st.success(f"¡Registro exitoso, {nombre}!")
                        st.markdown(f"""
                        ### 📥 Pasos para activar tu cuenta:
                        1. Realiza el pago en el botón de abajo.
                        2. Envía tu comprobante a: **fiscaxml@gmail.com**
                        3. Te responderemos con tu clave de acceso de 30 días.
                        """)
                        st.link_button("💳 PAGAR $299 MXN", "https://mpago.li/2JtyxYK")
                    else:
                        st.error("Por favor ingresa nombre y correo.")

# --- SECCIÓN: XML EXTRACTOR ---
elif opcion == "XML Extractor":
    st.header("📂 XML Extractor a Excel/SAT")
    bloqueado = False
    if not st.session_state.es_premium:
        max_archivos = 3
        intentos_restantes = 3 - st.session_state.intentos_gratuitos
        if intentos_restantes <= 0:
            st.error("🚫 Has agotado tus 3 oportunidades gratuitas.")
            bloqueado = True
        else:
            st.warning(f"⚠️ Modo Gratuito: Te quedan {intentos_restantes} oportunidades.")
    else:
        max_archivos = 800
    if not bloqueado:
        uploaded_files = st.file_uploader("Sube tus archivos XML", type="xml", accept_multiple_files=True)
        if uploaded_files:
            resultados = []
            for f in uploaded_files[:max_archivos]:
                res = extraer_datos_xml(f)
                if res: resultados.append(res)
            if resultados:
                df = pd.DataFrame(resultados)
                st.subheader("📊 Resumen de Totales por RFC")
                df_resumen = df.drop(columns=['Conceptos'])
                resumen_df = df_resumen.groupby("RFC_Emisor").agg({"IVA_8": "sum", "IVA_16": "sum", "Ret_IVA": "sum", "Ret_ISR": "sum", "Total_XML": "sum"}).reset_index()
                st.dataframe(resumen_df.style.format(precision=2), use_container_width=True)
                output = io.BytesIO()
                with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
                    df_resumen.to_excel(writer, index=False, sheet_name='Facturas')
                if st.download_button("📥 Descargar Excel", output.getvalue(), "reporte.xlsx"):
                    if not st.session_state.es_premium:
                        registrar_uso() 
                        st.rerun()

# --- SECCIÓN: CONVERSOR XML A PDF ---
elif opcion == "Conversor XML a PDF":
    st.header("📄 Conversor XML a PDF (Formato CFDI 4.0)")
    bloqueado = False
    if not st.session_state.es_premium:
        max_archivos = 3
        intentos_restantes = 3 - st.session_state.intentos_gratuitos
        if intentos_restantes <= 0:
            st.error("🚫 Has agotado tus 3 oportunidades gratuitas.")
            bloqueado = True
        else:
            st.warning(f"⚠️ Modo Gratuito: Te quedan {intentos_restantes}.")
    else:
        max_archivos = 100 
    if not bloqueado:
        files = st.file_uploader("Sube tus XML para convertir a PDF", type="xml", accept_multiple_files=True, key="pdf_conv")
        if files:
            st.subheader("📦 Descarga Masiva")
            zip_buffer = io.BytesIO()
            with zipfile.ZipFile(zip_buffer, "a", zipfile.ZIP_DEFLATED, False) as zip_file:
                for f in files[:max_archivos]:
                    datos_zip = extraer_datos_xml(f)
                    if datos_zip:
                        pdf_data = generar_pdf_viva(datos_zip)
                        zip_file.writestr(f.name.replace('.xml', '.pdf'), pdf_data)
            st.download_button(label="📥 Descargar todos los PDFs en un ZIP", data=zip_buffer.getvalue(), file_name="facturas_pdf.zip", mime="application/zip")
            st.divider()
            st.subheader("👁️ Previsualización Individual")
            for f in files[:max_archivos]:
                datos = extraer_datos_xml(f)
                if datos:
                    with st.expander(f"Archivo: {f.name} - ${datos['Total_XML']:,.2f}"):
                        col_a, col_b = st.columns([3, 1])
                        col_a.write(f"**Emisor:** {datos['Nombre_Emisor']} | **Receptor CP:** {datos['CP_Receptor']}")
                        pdf_bytes = generar_pdf_viva(datos)
                        col_b.download_button(label=f"⬇️ Descargar PDF", data=pdf_bytes, file_name=f"{f.name.replace('.xml', '.pdf')}", mime="application/pdf", key=f"btn_{f.name}")

# --- SECCIÓN: VALIDADOR SAT MASIVO ---
elif opcion == "Validador SAT Masivo":
    st.header("🔍 Validador de Estatus SAT (Tiempo Real)")
    bloqueado = False
    if not st.session_state.es_premium:
        max_archivos = 3
        intentos_restantes = 3 - st.session_state.intentos_gratuitos
        if intentos_restantes <= 0:
            st.error("🚫 Has agotado tus 3 oportunidades gratuitas.")
            bloqueado = True
        else:
            st.warning(f"⚠️ Modo Gratuito: Puedes validar hasta {max_archivos} archivos.")
    else:
        max_archivos = 100
    if not bloqueado:
        files = st.file_uploader("Sube tus XML para validar", type="xml", accept_multiple_files=True, key="sat_val")
        if files:
            if st.button("🚀 Iniciar Validación Masiva"):
                resultados_val = []
                progreso = st.progress(0)
                for i, f in enumerate(files[:max_archivos]):
                    datos = extraer_datos_xml(f)
                    if datos and datos["UUID"] != "No encontrado":
                        status = validar_sat(datos["RFC_Emisor"], datos["RFC_Receptor"], datos["Total_XML"], datos["UUID"])
                        resultados_val.append({
                            "Archivo": f.name,
                            "UUID": datos["UUID"],
                            "RFC Emisor": datos["RFC_Emisor"],
                            "Total": datos["Total_XML"],
                            "Estado SAT": status["Estado"],
                            "Cancelable": status["EsCancelable"]
                        })
                    progreso.progress((i + 1) / len(files[:max_archivos]))
                if resultados_val:
                    df_val = pd.DataFrame(resultados_val)
                    def color_status(val):
                        if val == 'Vigente': color = '#d4edda'
                        elif val == 'Cancelado': color = '#f8d7da'
                        else: color = '#fff3cd'
                        return f'background-color: {color}'
                    st.subheader("📋 Resultados de Validación")
                    st.dataframe(df_val.style.map(color_status, subset=['Estado SAT']), use_container_width=True)
                    csv = df_val.to_csv(index=False).encode('utf-8')
                    st.download_button("📥 Descargar Reporte (CSV)", csv, "validacion_sat.csv", "text/csv")
                    if not st.session_state.es_premium: st.session_state.intentos_gratuitos += 1

# --- NUEVA SECCIÓN: CONCILIADOR BANCARIO ---
elif opcion == "Conciliador Bancario":
    st.header("🏦 Conciliador XML vs Estado de Cuenta (Mejorado)")
    st.write("Carga tu archivo bancario y tus facturas.")
    
    col1, col2 = st.columns(2)
    with col1:
        excel_banco = st.file_uploader("1. Sube el Excel del Banco", type=["xlsx", "xls"], key="excel_bank")
    with col2:
        xmls_banco = st.file_uploader("2. Sube los XML a conciliar", type="xml", accept_multiple_files=True, key="xml_bank")

    if excel_banco and xmls_banco:
        st.divider()
        df_banco = pd.read_excel(excel_banco)
        st.info("Configuración de Conciliación:")
        columnas = df_banco.columns.tolist()
        
        c1, c2, c3 = st.columns(3)
        col_fecha = c1.selectbox("Columna de Fecha", columnas)
        col_monto = c2.selectbox("Columna de Monto", columnas)
        col_rfc_bank = c3.selectbox("Columna RFC (Opcional)", ["No tiene RFC"] + columnas)

        st.subheader("⚙️ Parámetros de búsqueda")
        c_margen, c_tipo = st.columns(2)
        margen_dias = c_margen.slider("Margen de diferencia de días (+/-)", 0, 10, 3)
        usar_rfc = False if col_rfc_bank == "No tiene RFC" else True

        if st.button("🔍 Iniciar Conciliación Inteligente"):
            datos_xml = []
            for f in xmls_banco:
                res = extraer_datos_xml(f)
                if res: datos_xml.append(res)
            df_xml = pd.DataFrame(datos_xml)
            
            df_banco['Fecha_Dt'] = pd.to_datetime(df_banco[col_fecha])
            df_banco['_Monto_Abs'] = df_banco[col_monto].abs().round(2)
            df_xml['Fecha_Dt'] = pd.to_datetime(df_xml['Fecha'])
            df_xml['Total_XML'] = df_xml['Total_XML'].round(2)

            resultados_finales = []
            xmls_ya_usados = set()

            for idx, row_bank in df_banco.iterrows():
                candidatos = df_xml[df_xml['Total_XML'] == row_bank['_Monto_Abs']]
                
                if usar_rfc and not candidatos.empty:
                    rfc_bank_val = str(row_bank[col_rfc_bank]).strip().upper()
                    candidatos = candidatos[(candidatos['RFC_Emisor'] == rfc_bank_val) | (candidatos['RFC_Receptor'] == rfc_bank_val)]

                match_encontrado = None
                if not candidatos.empty:
                    fecha_min = row_bank['Fecha_Dt'] - timedelta(days=margen_dias)
                    fecha_max = row_bank['Fecha_Dt'] + timedelta(days=margen_dias)
                    candidatos_fecha = candidatos[(candidatos['Fecha_Dt'] >= fecha_min) & (candidatos['Fecha_Dt'] <= fecha_max)]
                    
                    for _, cand in candidatos_fecha.sort_values(by='Fecha_Dt').iterrows():
                        if cand['UUID'] not in xmls_ya_usados:
                            match_encontrado = cand
                            xmls_ya_usados.add(cand['UUID'])
                            break

                res_row = row_bank.to_dict()
                if match_encontrado is not None:
                    res_row.update({"Estatus": "✅ Conciliado", "Factura_Archivo": match_encontrado['Archivo'], "Factura_UUID": match_encontrado['UUID']})
                else:
                    res_row.update({"Estatus": "❌ Sin XML", "Factura_Archivo": "", "Factura_UUID": ""})
                resultados_finales.append(res_row)

            df_final = pd.DataFrame(resultados_finales)
            st.subheader("📋 Reporte de Conciliación")
            def color_conciliacion(val):
                color = '#d4edda' if val == '✅ Conciliado' else '#f8d7da'
                return f'background-color: {color}'

            cols_to_show = [c for c in df_final.columns if not c.startswith('_') and c != 'Fecha_Dt']
            st.dataframe(df_final[cols_to_show].style.map(color_conciliacion, subset=['Estatus']), use_container_width=True)
            out_conc = io.BytesIO()
            with pd.ExcelWriter(out_conc, engine='xlsxwriter') as writer:
                df_final[cols_to_show].to_excel(writer, index=False, sheet_name='Conciliación')
            st.download_button("📥 Descargar Conciliación (Excel)", out_conc.getvalue(), "conciliacion_pro.xlsx")

        from streamlit_gsheets import GSheetsConnection

# --- SECCIÓN: MI SUSCRIPCIÓN (MODO NUBE + BLOQUEO SIMULTÁNEO) ---
elif opcion == "Mi Suscripción":
    st.header("💎 Gestión de Suscripción Pro")
    
    # Recuperar ID de equipo local
    identidad_pc = st_javascript("localStorage.getItem('id_dispositivo_pro');")
    
    try:
        conn = st.connection("gsheets", type=GSheetsConnection)
    except:
        st.error("Error de conexión a la base de datos.")
        st.stop()
    
    def obtener_datos_claves():
        return conn.read(ttl=0)

    # 1. LÓGICA SI YA ESTÁ LOGUEADO
    if st.session_state.get("es_premium"):
        if st.session_state.get("es_admin"):
            st.success("👑 MODO ADMINISTRADOR ACTIVO")
            
            # --- BOTÓN EXCLUSIVO PARA TI (EL ADMIN) ---
            st.info("🛠️ Herramientas de Control:")
            if st.button("🧹 Resetear Memoria de este Equipo (Limpiar ID)"):
                st_javascript("localStorage.removeItem('id_dispositivo_pro');")
                st.success("¡Memoria local limpiada con éxito!")
            
            st.divider()
            
            if st.button("🔴 Cerrar Sesión Admin"):
                st.session_state.clear()
                st.rerun()
        else:
            # VISTA DE CLIENTE NORMAL
            st.success("✅ ACCESO PREMIUM ACTIVO")
            fecha_str = st.session_state.get("fecha_vencimiento", "2000-01-01")
            try:
                f_vence = datetime.strptime(str(fecha_str), '%Y-%m-%d')
                dias_restantes = (f_vence - datetime.now()).days
                st.metric("Días de vigencia", f"{max(0, dias_restantes)} días")
            except:
                st.caption("Calculando vigencia...")

            if st.button("🔓 Cerrar Sesión"):
                st.session_state.clear()
                st.rerun()

    # 2. LÓGICA DE LOGIN (Si no está logueado)
    else:
        st.warning("Ingresa tu clave para activar el modo PRO.")
        clave_ingresada = st.text_input("Clave de Acceso:", type="password")
        
        if st.button("Validar Acceso"):
            clave_limpia = clave_ingresada.strip()
            
            # --- PRIORIDAD 1: ENTRAR COMO ADMIN (SALTA TODOS LOS BLOQUEOS) ---
            if clave_limpia == st.secrets["seguridad"]["clave_maestra"]:
                st.session_state.es_premium = True
                st.session_state.es_admin = True
                st.success("Acceso Admin concedido. Ahora puedes limpiar la memoria.")
                st.rerun()

            # --- PRIORIDAD 2: ENTRAR COMO CLIENTE (SUJETO A REGLAS) ---
            try:
                df_claves = obtener_datos_claves()
                if clave_limpia in df_claves['clave'].values:
                    datos_clave = df_claves[df_claves['clave'] == clave_limpia].iloc[0]
                    fecha_vence = datetime.strptime(str(datos_clave['vencimiento']), '%Y-%m-%d')
                    
                    # I. Verificar Vencimiento
                    if datetime.now() > fecha_vence:
                        st.error("❌ ESTA CLAVE HA EXPIRADO.")
                    
                    # II. Verificar Binding (Solo para clientes)
                    elif identidad_pc and identidad_pc != "null" and identidad_pc != "" and identidad_pc != f"EQ-{clave_limpia}":
                        st.error("🚫 ESTA CLAVE YA ESTÁ VINCULADA A OTRO EQUIPO.")
                        st.info("Inicia sesión como ADMIN con tu clave maestra para resetear este equipo.")
                    
                    # III. Acceso Concedido
                    else:
                        st_javascript(f"localStorage.setItem('id_dispositivo_pro', 'EQ-{clave_limpia}');")
                        st.session_state.es_premium = True
                        st.session_state.clave_activa = clave_limpia
                        st.session_state.fecha_vencimiento = str(datos_clave['vencimiento'])
                        st.rerun()
                else:
                    st.error("❌ Clave no válida.")
            except Exception as e:
                st.error(f"Error de base de datos: {e}")