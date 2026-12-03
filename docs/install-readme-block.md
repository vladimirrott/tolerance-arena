## Install

```sh
# Linux x86_64, no API key. install.sh asks before it fetches uv and Python 3.12.
curl -fsSLO https://raw.githubusercontent.com/vladimirrott/tolerance-arena/v0.1.0/install.sh && sh install.sh
arena sweep --angles-deg 0,30,45,60,90 --offsets-mm=-1.2   # failure_found: a 0.8 mm gap at 45 degrees
uvx --from git+https://github.com/vladimirrott/tolerance-arena@v0.1.0 arena doctor   # or try it without installing
# Other routes, requirements and fixes: docs/install.md
```
