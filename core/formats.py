"""File types the viewer opens (no imports, so the UI can use it without loading PyMuPDF)."""

# Images MuPDF reads; each becomes PDF pages that fit on A4 (core.document._as_pdf)
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff")
# Everything that can be opened or inserted (.hwp is refused with a message, so it is offered too)
OPEN_EXTS = (".pdf", ".hwpx", ".hwp") + IMAGE_EXTS
