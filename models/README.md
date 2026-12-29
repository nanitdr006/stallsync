# Person-finding models (background blur)

`u2netp.onnx` (4.6 MB) is built in: Dear Moments uses it to find the people in a photo so the
background can be blurred, fully offline.

The better model, `u2net_human_seg.onnx` (170 MB), is not in the installer. Download it once from
**Settings → Background blur** (or copy the file into the `models` folder of the data folder,
e.g. `C:\DearMoments\models`).

Both models are U^2-Net by Xuebin Qin et al., Apache License 2.0
(https://github.com/xuebinqin/U-2-Net), in the ONNX form published by the rembg project
(https://github.com/danielgatis/rembg, MIT).
