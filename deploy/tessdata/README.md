# Tesseract English model (OCR for the Game Manual system)

`eng.traineddata` is the English LSTM model from the Tesseract project's `tessdata_fast` repository, release tag
`4.1.0` (https://github.com/tesseract-ocr/tessdata_fast/raw/4.1.0/eng.traineddata), unmodified.

- sha256: `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2`
- size: 4,113,088 bytes
- license: Apache License 2.0 (`LICENSE`, copied from the same release)

`data/manual_ocr.py` refuses to use a model whose sha256 differs from the one pinned there (`TESSDATA_SHA256`), so OCR
is unavailable rather than run with an unknown model. The engine itself is the `tesserocr` wheel (it bundles the
Tesseract library), so neither the development machine nor Render needs a system install.
