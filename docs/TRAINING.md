# Training
Use synthetic or authorized recordings, annotate HUD features, split by recording and ship to prevent leakage. Freeze validation/test sets. Track dataset hashes, seed, model version, metrics and hardware. Train desktop only; BF16 optional after accuracy validation. Export ONNX and compare outputs against PyTorch with declared tolerance. No model trained yet.
