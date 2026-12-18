<div align="center">
  <img src="logo.png" alt="OWUI-Codebox-MCP logo" width="200">

# OWUI-Codebox-MCP

[![App image](https://github.com/Th3R3alDuk3/OWUI-Codebox-MCP/actions/workflows/app.yml/badge.svg)](https://github.com/Th3R3alDuk3/OWUI-Codebox-MCP/actions/workflows/app.yml)
[![Python](https://img.shields.io/badge/python-3.13%2B-blue)](pyproject.toml)
[![License](https://img.shields.io/github/license/Th3R3alDuk3/OWUI-Codebox-MCP)](LICENSE)

</div>

> Isolated Python sandboxes for OpenWebUI via MCP.

- **Notebook sessions:** Python runs as cells in a Jupyter kernel; variables,
  packages and files carry over.
- **Isolated:** each user gets a microVM with its own kernel, built on
  [microsandbox](https://github.com/superradcompany/microsandbox).
- **Files:** OpenWebUI attachments go in, produced files come back as
  OpenWebUI files with ID and download path.
- **Closed network:** a microVM reaches only the package index.
- **Offline toolkit:** besides data, plots, Office, PDF and archives, the
  model reads text in images, cuts out image backgrounds, speaks, transcribes
  and builds explainer videos.

## 🚀 Setup

Requires a Linux host with **KVM** and Docker.

1. Build the images. [Dockerfile.sandbox](docker/Dockerfile.sandbox) lists the
   preinstalled packages; they are unpinned, so a rebuild updates them. The
   build copies the models from `docker/models`, which
   [fetch-models.sh](docker/fetch-models.sh) fills (about 1 GB).

   ```bash
   docker/fetch-models.sh
   docker build -f docker/Dockerfile.sandbox -t owui-codebox-sandbox docker
   docker build -f docker/Dockerfile.app -t owui-codebox-mcp .
   ```

2. Create the configuration, then set `JWT_ISSUER` to the Keycloak realm,
   `https://<keycloak>/realms/<realm>`, exactly as its tokens name it in
   `iss`. `JWT_JWKS_URI` takes the realm's signing keys,
   `<JWT_ISSUER>/protocol/openid-connect/certs`, and `OWUI_BASE_URL` an
   OpenWebUI URL, both reachable from this server. For corporate or
   self-signed CAs, mount a PEM bundle with every CA to trust and set
   `SSL_CERT_FILE` to it.

   ```bash
   cp .env.example .env
   ```

3. Start the server and load the sandbox image into it. The volume keeps loaded
   images across restarts.

   ```bash
   docker run -d -p 8000:8000 \
     --name owui-codebox-mcp \
     --restart unless-stopped \
     --device /dev/kvm \
     -v owui-codebox-data:/root/.microsandbox \
     --env-file .env \
     owui-codebox-mcp
   docker save owui-codebox-sandbox \
     | docker exec -i owui-codebox-mcp msb load
   ```

4. Connect OpenWebUI, signing users in through the same Keycloak realm: add
   an **MCP** tool server at `http://<host>:8000/mcp` with auth **OAuth**.
   For input and output files the server exchanges the user's token for an
   OpenWebUI token, so OpenWebUI needs `ENABLE_OAUTH_TOKEN_EXCHANGE=true` and
   `OAUTH_TOKEN_EXCHANGE_TRUSTED_CLIENT_IDS` set to its client ID; Keycloak
   then has to add that client to the token's audience (audience mapper).
   `ENABLE_BEARER_SESSIONS` must stay on (the default), and with `ENABLE_MFA`
   set `MFA_ALLOW_OAUTH_BYPASS=true`.

### Prebuilt images

CI publishes both images to ghcr.io. The sandbox image is rebuilt monthly.

| Image | Use |
|---|---|
| `ghcr.io/th3r3alduk3/owui-codebox-mcp:latest` | Replaces the local server build |
| `ghcr.io/th3r3alduk3/owui-codebox-sandbox:latest` | Goes into `SANDBOX_IMAGE` |

Pull the sandbox image beforehand, as a pull on the first tool call can outlast
the client's tool timeout. `--force` fetches updates.

```bash
docker exec owui-codebox-mcp msb pull \
  ghcr.io/th3r3alduk3/owui-codebox-sandbox:latest
```

`SANDBOX_IMAGE` accepts any OCI reference to an image with `uv` and
`ipykernel`; only this image has the guides in `/opt/guides` that the tool
description points to. Registry credentials, plain-HTTP registries and
custom CAs go into `~/.microsandbox/config.json` in the `owui-codebox-data`
volume.

### Own package index

`packages` are installed as prebuilt wheels from `SANDBOX_INDEX_URL`, by default
PyPI. For an index in the LAN such as Nexus or devpi:

| Setting | Value |
|---|---|
| `SANDBOX_INDEX_URL` | Index URL, by name and not by IP address |
| `SANDBOX_INDEX_INSECURE` | `true`, if the index uses an own certificate |
| `SANDBOX_PROXY` | `IP:port`, if the index is only reachable through an HTTP proxy |

> [!WARNING]
> Code in the sandbox can reach the index too, so it must not accept anonymous
> uploads.

A proxy receives `http://` and `https://` targets as CONNECT by IP address and
has to allow that address and port. Names must still resolve on the server, and
image pulls bypass the proxy.

Build the sandbox image against the same index. Behind a proxy, add
`--build-arg HTTPS_PROXY=http://<ip>:<port>`. Apart from the index, the build
only needs the apt mirror and `docker/models`, fetched on a machine with
internet access.

```bash
docker build -f docker/Dockerfile.sandbox \
  --build-arg UV_DEFAULT_INDEX=https://nexus.example.com/repository/pypi/simple \
  --build-arg UV_INSECURE_HOST=nexus.example.com \
  -t owui-codebox-sandbox docker
```

For the server image, set the index in the `[tool.uv]` block of
[pyproject.toml](pyproject.toml) and run `uv lock`.

## 🛠️ Tools

| Tool | Description |
|---|---|
| `run_python` | Run Python as notebook cells in the user's microVM with optional packages, input/output files and image viewing |
| `list_python_packages` | List packages already installed in the sandbox image |

Each user has one session: a microVM with its kernel, packages and files. It
ends `SANDBOX_IDLE_TIMEOUT` seconds after its last call, after
`SANDBOX_MAX_DURATION` at the latest, or with the server. When all
`MAX_CONCURRENT_SANDBOXES` slots are taken, a new session takes the slot of the
longest idle one once that has been idle for `SANDBOX_MIN_IDLE` seconds;
otherwise the server turns it away. The first result of a new session carries
`new_session: true`, so the model knows earlier state is gone.

`view_images` shows the model up to three images and needs a vision model.
Images stay in the chat's context and are sent again with every later message,
so the tool description reserves this for exceptions.

## 🧰 Sandbox image

[Dockerfile.sandbox](docker/Dockerfile.sandbox) preinstalls packages for data,
plots and diagrams, images, Office documents, PDFs and archives (ZIP, 7z, tar
and Zstandard). For documents, text in images, background removal, speech and
explainer videos, all offline, the tool description points the model to a
guide in `/opt/guides`:

| Guide | Covers | With |
|---|---|---|
| [documents.md](docker/guides/documents.md) | PDF, Word, Excel and PowerPoint files | WeasyPrint, reportlab, openpyxl, python-pptx, LibreOffice |
| [ocr.md](docker/guides/ocr.md) | Text in photos, screenshots and scans; searchable PDFs | [RapidOCR](https://github.com/RapidAI/RapidOCR) with its PP-OCR models (Apache-2.0), Tesseract |
| [image.md](docker/guides/image.md) | Removing an image's background | [rembg](https://github.com/danielgatis/rembg) (MIT) with the [IS-Net](https://github.com/xuebinqin/DIS) model isnet-general-use (Apache-2.0) |
| [audio.md](docker/guides/audio.md) | Speech in 31 languages, transcription in 25, who spoke when | [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) with [Supertonic 3](https://huggingface.co/Supertone/supertonic-3) (OpenRAIL-M), [Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) (CC-BY-4.0), Silero VAD, pyannote and TitaNet |
| [video.md](docker/guides/video.md) | Explainer videos from narrated HTML scenes, without a video model | Headless Chromium through Playwright, ffmpeg |

Speech recognition holds about 1 GiB until the session ends and rendering
needs another half GiB, so set `SANDBOX_MEMORY` to 3072 for both in one
session.

## 🔒 Security & limits

[.env.example](.env.example) lists all settings.

- **Access:** requests need an access token of the `JWT_ISSUER` realm signed
  with RS256, with the user in the `sub` claim; input and output files go
  through the OpenWebUI account it is exchanged for. Use a TLS reverse proxy
  outside a trusted network.
- **Isolation:** every session boots its own microVM with its own Linux kernel
  (KVM via libkrun), the restricted in-guest security profile and fixed
  RAM/vCPU caps. Plan for up to `MAX_CONCURRENT_SANDBOXES` × `SANDBOX_MEMORY`
  of RAM.
- **Network:** a microVM's policy allows the host and port of
  `SANDBOX_INDEX_URL`, for PyPI also `files.pythonhosted.org`, both by name,
  and denies everything else, name resolution included. HTTPS is
  intercepted, so an allowed host cannot be asked for another site.
- **Disk:** a microVM can write 4 GiB to its own disk (microsandbox default),
  `packages` included; it is removed when the session ends.
- **Files:** only regular files under `/sandbox` come back.

microsandbox keeps `/dev/kvm` out of the microVM. As a second layer, turn nested
virtualization off on the host (`kvm_amd` on AMD), so its code stays out of
reach if that ever changes:

```bash
echo "options kvm_intel nested=0" | sudo tee /etc/modprobe.d/kvm-nested.conf
sudo modprobe -r kvm_intel && sudo modprobe kvm_intel
```
