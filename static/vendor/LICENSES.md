# Vendored files (served locally; no CDN)

Fetched once with npm (`npm install @ricky0123/vad-web`, which pulls onnxruntime-web) on 2026-12-02 and copied
here unchanged. Not served: this file. Update by repeating the npm step and replacing the files and hashes.

| File | Package | Version | Licence |
|---|---|---|---|
| vad.bundle.min.js, vad.worklet.bundle.min.js, silero_vad_v5.onnx | @ricky0123/vad-web (includes the Silero VAD v5 model, snakers4/silero-vad) | 0.0.31 | ISC (vad-web), MIT (Silero VAD) |
| ort.wasm.min.js, ort-wasm-simd-threaded.mjs, ort-wasm-simd-threaded.wasm | onnxruntime-web | 1.31.1 | MIT (Microsoft) |

The npm packages ship no separate licence files; the licences are declared in their package.json
(`"license": "ISC"` / `"MIT"`) and in `bundle.min.js.LICENSE.txt` of vad-web.

sha256:
```
4b3f72db78dc5f65c0ba9047a9033581e15fe57810a3ac5742aca274d1702e1f  vad.bundle.min.js
8a48fdc7429948a2fde3d29a84bb1a64c1f67b4ba578ccaa7548b7f989f06a74  vad.worklet.bundle.min.js
2623a2953f6ff3d2c1e61740c6cdb7168133479b267dfef114a4a3cc5bdd788f  silero_vad_v5.onnx
b8a78c408c40da65fdc8ba0846f7b2948e92a4c6d6b23cc8e4165e428ad95443  ort.wasm.min.js
30ed0b5cd1182ede931fea448afb567d4dc705ec957af09f108a2be5f770dac3  ort-wasm-simd-threaded.mjs
4b884c203b0fa48d057be3332c65513ff85aa3c5bddd6946acc0fab7ecda001d  ort-wasm-simd-threaded.wasm
```

## pdf.js (static/vendor/pdfjs/)

Fetched once with `npm pack pdfjs-dist@4.10.38` on 2026-12-15; the legacy build (`legacy/build/`, works on older
Safari) copied here unchanged together with the package LICENSE. Total about 1.8 MB.

| File | Package | Version | Licence |
|---|---|---|---|
| pdfjs/pdf.min.mjs, pdfjs/pdf.worker.min.mjs, pdfjs/LICENSE | pdfjs-dist (Mozilla pdf.js, legacy build) | 4.10.38 | Apache-2.0 (Mozilla) |

sha256:
```
44ec6f011027ee77791386b66c14876a5fc29e20bf0433c07c6726fff7212b72  pdfjs/pdf.min.mjs
bd88805178a26c729db8c0107a5b630cb900ec070f4d8c7529a3e45530afd41d  pdfjs/pdf.worker.min.mjs
0d542e0c8804e39aa7f37eb00da5a762149dc682d7829451287e11b938e94594  pdfjs/LICENSE
```
