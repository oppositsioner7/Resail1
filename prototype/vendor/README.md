# Photo search files

Everything the app needs to recognise a photo on the phone. Nothing is sent
to a server: the photo stays on the device.

| File | What | Licence |
|---|---|---|
| `transformers.min.js` | Transformers.js 3.8.1 (Hugging Face) | Apache-2.0, `transformers-LICENSE` |
| `ort-wasm-simd-threaded.jsep.*` | ONNX Runtime Web 1.22 (Microsoft) | MIT, `onnxruntime-web-LICENSE` |
| `models/Xenova/mobileclip_s0/` | MobileCLIP-S0 image encoder (Apple), fp16 ONNX from huggingface.co/Xenova/mobileclip_s0 | Apple licence, `models/Xenova/mobileclip_s0/LICENSE` |
| `ort.min.mjs` | ONNX Runtime Web 1.22.0-dev.20250409 (Microsoft), same build as the wasm | MIT, `onnxruntime-web-LICENSE` |
| `models/paddleocr/` | PP-OCRv3 text detector and PP-OCRv5 English recogniser (PaddlePaddle), ONNX from huggingface.co/monkt/paddleocr-onnx | Apache-2.0, `transformers-LICENSE` (same text) |

The product side of the search (`../vis.bin`, `../vis.json`) is built by
`ingest/image_index.py` with the same model file.
