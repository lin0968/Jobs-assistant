"""Minimal blank OpenDocument files (text, spreadsheet, presentation)."""
from __future__ import annotations

import io
import zipfile

EXT = {"writer": "odt", "calc": "ods", "impress": "odp"}
_KIND = {"odt": "text", "ods": "spreadsheet", "odp": "presentation"}
_BODY = {
    "odt": "<office:text><text:p/></office:text>",
    "ods": '<office:spreadsheet><table:table table:name="Sheet1"><table:table-column/><table:table-row>'
           "<table:table-cell/></table:table-row></table:table></office:spreadsheet>",
    "odp": '<office:presentation><draw:page draw:name="Slide 1" draw:master-page-name="Default"/></office:presentation>',
}
_NS = " ".join(f'xmlns:{p}="urn:oasis:names:tc:opendocument:xmlns:{u}:1.0"' for p, u in (
    ("office", "office"), ("text", "text"), ("table", "table"), ("draw", "drawing"), ("style", "style"),
    ("fo", "xsl-fo-compatible")))
_HEAD = '<?xml version="1.0" encoding="UTF-8"?>'


def blank(ext: str) -> bytes:
    mime = f"application/vnd.oasis.opendocument.{_KIND[ext]}"
    size = ('fo:page-width="28cm" fo:page-height="15.75cm" style:print-orientation="landscape"' if ext == "odp"
            else 'fo:page-width="21cm" fo:page-height="29.7cm" fo:margin-top="2cm" fo:margin-bottom="2cm" '
                 'fo:margin-left="2cm" fo:margin-right="2cm"')
    master = "Default" if ext == "odp" else "Standard"
    styles = (f'{_HEAD}<office:document-styles {_NS} office:version="1.3"><office:automatic-styles>'
              f'<style:page-layout style:name="pm1"><style:page-layout-properties {size}/></style:page-layout>'
              f'</office:automatic-styles><office:master-styles><style:master-page style:name="{master}" '
              'style:page-layout-name="pm1"/></office:master-styles></office:document-styles>')
    content = (f'{_HEAD}<office:document-content {_NS} office:version="1.3"><office:body>{_BODY[ext]}</office:body>'
               "</office:document-content>")
    m = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
    manifest = (f'{_HEAD}<manifest:manifest xmlns:manifest="{m}" manifest:version="1.3">'
                f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{mime}"/>'
                '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
                '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/></manifest:manifest>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", mime, zipfile.ZIP_STORED)   # must be first and uncompressed
        z.writestr("content.xml", content)
        z.writestr("styles.xml", styles)
        z.writestr("META-INF/manifest.xml", manifest)
    return buf.getvalue()
