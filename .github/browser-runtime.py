"""Emit only verified browser runtime assets. Never fetch model weights during builds."""
import base64
import hashlib
import io
from pathlib import Path
import tarfile
from urllib.request import urlopen

OUT = Path("output/runtime")
OUT.mkdir(parents=True, exist_ok=True)
CACHE = Path("release/browser-build")
CACHE.mkdir(parents=True, exist_ok=True)


def checked(url, expected):
    path = CACHE / url.split("/")[-1]
    data = path.read_bytes() if path.is_file() else urlopen(url, timeout=90).read()
    digest = (hashlib.sha256(data).hexdigest() if len(expected) == 64
              else base64.b64encode(hashlib.sha512(data).digest()).decode())
    if digest != expected:
        raise ValueError("Integrity failure for " + path.name)
    if not path.exists():
        path.write_bytes(data)
    return data


def npm(package, version, checksum, members):
    name = package.split("/")[-1]
    url = f"https://registry.npmjs.org/{package}/-/{name}-{version}.tgz"
    with tarfile.open(fileobj=io.BytesIO(checked(url, checksum)), mode="r:gz") as bundle:
        for source, output in members.items():
            entry = bundle.getmember("package/" + source)
            if not entry.isfile():
                raise ValueError(source)
            (OUT / output).write_bytes(bundle.extractfile(entry).read())


stem = "ort-wasm-simd-threaded.asyncify"
npm("@huggingface/transformers", "4.4.0",
    "QVUBzFXaUDpzPHCCNmSVSEUX/zWByHlJe4R0ci6uQaio0j8DAhHpzLjTESIfL6s5BMyIajmjTpc4YHPndVXOsw==",
    {"dist/transformers.min.js": "transformers.min.js", "LICENSE": "transformers-license.txt"})
npm("onnxruntime-web", "1.31.1",
    "5GeH+bWQ+HxM10z7erGlsWqryrwMbSvm/1tkIsKTT48g0fI19VXVVC435t4t7VsPdSQeS7NmuZPXrQ73k82URw==",
    {"dist/" + stem + ext: stem + ext for ext in (".mjs", ".wasm")})
base = "https://raw.githubusercontent.com/microsoft/onnxruntime/6af1a932e2286d5c58166085d24c68783033edee/"
for name, digest in [
    ("LICENSE", "2f07c72751aed99790b8a4869cf2311df85a860b22ded05fa22803587a48922c"),
    ("ThirdPartyNotices.txt", "143764b952fdb1a7c69ce653bfba74a7744d6a8a573bfb73e235fba356c83de3"),
]:
    (OUT / ("onnx-" + name.removesuffix(".txt") + ".txt")).write_bytes(checked(base + name, digest))
