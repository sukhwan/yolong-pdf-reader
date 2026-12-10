"""Minimal pptx writer (session 10): one slide per page, the page as a JPEG picture (looks exact, not editable).

PowerPoint refuses a package without a slide master, a slide layout and a theme, so the smallest valid ones
are written here. Slide size = the first page's size; other pages are fitted and centered (letterboxed).
"""
from __future__ import annotations

from core.export import SLIDE_DPI, Cancelled
from core.export.ooxml import BASE_DEFAULTS, DOC_REL, content_types, rels, zip_parts

EMU = 12700  # per point
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS = f'xmlns:a="{A}" xmlns:r="{DOC_REL}" xmlns:p="{P}"'
CT = "application/vnd.openxmlformats-officedocument"
EMPTY_TREE = ('<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
              '<p:grpSpPr/>{}</p:spTree>')

MASTER = (f'<p:sldMaster {NS}><p:cSld>{EMPTY_TREE.format("")}</p:cSld>'
          '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3"'
          ' accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
          '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst></p:sldMaster>')
LAYOUT = (f'<p:sldLayout {NS} type="blank" preserve="1"><p:cSld name="Blank">{EMPTY_TREE.format("")}</p:cSld>'
          '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>')


def _theme() -> str:
    colors = "".join(f'<a:{n}><a:srgbClr val="{v}"/></a:{n}>' for n, v in (
        ("dk1", "000000"), ("lt1", "FFFFFF"), ("dk2", "44546A"), ("lt2", "E7E6E6"), ("accent1", "4472C4"),
        ("accent2", "ED7D31"), ("accent3", "A5A5A5"), ("accent4", "FFC000"), ("accent5", "5B9BD5"),
        ("accent6", "70AD47"), ("hlink", "0563C1"), ("folHlink", "954F72")))
    font = '<a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/>'
    fill = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    line = f'<a:ln w="9525">{fill}</a:ln>'
    effect = "<a:effectStyle><a:effectLst/></a:effectStyle>"
    return (f'<a:theme xmlns:a="{A}" name="Office"><a:themeElements>'
            f'<a:clrScheme name="Office">{colors}</a:clrScheme>'
            f'<a:fontScheme name="Office"><a:majorFont>{font}</a:majorFont><a:minorFont>{font}</a:minorFont></a:fontScheme>'
            f'<a:fmtScheme name="Office"><a:fillStyleLst>{fill * 3}</a:fillStyleLst>'
            f'<a:lnStyleLst>{line * 3}</a:lnStyleLst><a:effectStyleLst>{effect * 3}</a:effectStyleLst>'
            f'<a:bgFillStyleLst>{fill * 3}</a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>')


def _slide(k: int, cx: int, cy: int, size) -> str:
    w, h = size
    fit = min(cx / w, cy / h)
    pw, ph = int(w * fit), int(h * fit)
    pic = (f'<p:pic><p:nvPicPr><p:cNvPr id="2" name="Page {k}"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/>'
           '</p:cNvPicPr><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed="rId2"/><a:stretch><a:fillRect/>'
           f'</a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x="{(cx - pw) // 2}" y="{(cy - ph) // 2}"/>'
           f'<a:ext cx="{pw}" cy="{ph}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')
    return (f'<p:sld {NS}><p:cSld>{EMPTY_TREE.format(pic)}</p:cSld>'
            '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>')


def write_pptx(doc, pages, step) -> bytes:
    w, h = doc.page_size(pages[0])
    cx = min(max(int(w * EMU), 914400), 51206400)   # PowerPoint's allowed slide size range
    cy = min(max(int(h * EMU), 914400), 51206400)
    parts, overrides, slide_ids = {}, {}, []
    for k, index in enumerate(pages, 1):
        if not step(k - 1):
            raise Cancelled
        parts[f"ppt/media/image{k}.jpeg"] = doc.page_image(index, SLIDE_DPI / 72, "jpeg")
        parts[f"ppt/slides/slide{k}.xml"] = _slide(k, cx, cy, doc.page_size(index))
        parts[f"ppt/slides/_rels/slide{k}.xml.rels"] = rels([
            ("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml"), ("rId2", "image", f"../media/image{k}.jpeg")])
        overrides[f"ppt/slides/slide{k}.xml"] = f"{CT}.presentationml.slide+xml"
        slide_ids.append(f'<p:sldId id="{255 + k}" r:id="rId{k + 2}"/>')
    overrides.update({
        "ppt/presentation.xml": f"{CT}.presentationml.presentation.main+xml",
        "ppt/slideMasters/slideMaster1.xml": f"{CT}.presentationml.slideMaster+xml",
        "ppt/slideLayouts/slideLayout1.xml": f"{CT}.presentationml.slideLayout+xml",
        "ppt/theme/theme1.xml": f"{CT}.theme+xml",
    })
    parts.update({
        "[Content_Types].xml": content_types({**BASE_DEFAULTS, "jpeg": "image/jpeg"}, overrides),
        "_rels/.rels": rels([("rId1", "officeDocument", "ppt/presentation.xml")]),
        "ppt/presentation.xml": (
            f'<p:presentation {NS}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
            f'<p:sldIdLst>{"".join(slide_ids)}</p:sldIdLst><p:sldSz cx="{cx}" cy="{cy}"/>'
            '<p:notesSz cx="6858000" cy="9144000"/></p:presentation>'),
        "ppt/_rels/presentation.xml.rels": rels(
            [("rId1", "slideMaster", "slideMasters/slideMaster1.xml"), ("rId2", "theme", "theme/theme1.xml")]
            + [(f"rId{k + 2}", "slide", f"slides/slide{k}.xml") for k in range(1, len(pages) + 1)]),
        "ppt/slideMasters/slideMaster1.xml": MASTER,
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": rels([
            ("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml"), ("rId2", "theme", "../theme/theme1.xml")]),
        "ppt/slideLayouts/slideLayout1.xml": LAYOUT,
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": rels([("rId1", "slideMaster", "../slideMasters/slideMaster1.xml")]),
        "ppt/theme/theme1.xml": _theme(),
    })
    return zip_parts(parts)
