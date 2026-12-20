"""Reading text in the game (Settings › Screen Reading, off until the user turns it on).

PaddleOCR's PP-OCRv5 mobile models (Apache-2.0) run on the onnxruntime NOVA
already ships for speech, with numpy around them: no OpenCV, no PaddlePaddle. One model
finds lines of text in a picture, the other reads a line. Reading a spot you already know,
like a button or a scanner value, needs only the second. See docs/OCR.md.
"""
