# Photo search files

Everything the app needs to recognise a photo on the phone. Nothing is sent
to a server: the photo stays on the device.

| File | What | Licence |
|---|---|---|
| `transformers.min.js` | Transformers.js 3.8.1 (Hugging Face) | Apache-2.0, `transformers-LICENSE` |
| `ort-wasm-simd-threaded.jsep.*` | ONNX Runtime Web 1.22 (Microsoft) | MIT, `onnxruntime-web-LICENSE` |
| `models/Xenova/mobileclip_s0/` | MobileCLIP-S0 image encoder (Apple), fp16 ONNX from huggingface.co/Xenova/mobileclip_s0 | Apple licence, `models/Xenova/mobileclip_s0/LICENSE` |

The product side of the search (`../vis.bin`, `../vis.json`) is built by
`ingest/image_index.py` with the same model file.
