export const revision = "64da57285918e20ea79ea5c88eed7197933abaa8";
export const model = "Xenova/whisper-base";
export const prefix = "https://huggingface.co/" + model + "/resolve/" + revision + "/";
export const cacheName = "transcriball-whisper-" + revision;
export const files = {
  "config.json": [
    2248,
    "d1d347fdb422e6347c2f843a90d375aa67ea3f4b3e20d2c3075f9a9f6243685b"
  ],
  "generation_config.json": [
    3776,
    "3bba359e33fdd6dc1c10f71846a477d339b0242f462f70ea1dd73274caa38d05"
  ],
  "onnx/decoder_model_merged_quantized.onnx": [
    53707539,
    "a6beb6baabb66f00b6a686d828c95ffca6146d51900cbad0266cad38f64cf861"
  ],
  "onnx/encoder_model_quantized.onnx": [
    23200850,
    "3e345e977b55620a37c0c2b2af0644e019afdfad562dcf71eb929bb7274285f9"
  ],
  "preprocessor_config.json": [
    339,
    "a6a76d28c93edb273669eb9e0b0636a2bddbb1272c3261e47b7ca6dfdbac1b8d"
  ],
  "tokenizer.json": [
    2480466,
    "27fc476bfe7f17299480be2273fc0608e4d5a99aba2ab5dec5374b4482d1a566"
  ],
  "tokenizer_config.json": [
    282683,
    "2a4c4281cf9f51ac6ccc406fdc711a087afe6530f671fa7b80953edc498275ce"
  ]
};
export const total = Object.values(files).reduce((s, [size]) => s + size, 0);
// The inference runtime comes from this site. The build checks that the size is right.
export const runtimeSize = 28747738;
