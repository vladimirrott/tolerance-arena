# Third-party notices

ToleranceArena is licensed under the EUPL-1.2 (see [LICENSE](LICENSE)). This file covers the software that other people wrote and that this project installs, builds into its web viewer or draws on. It gives each package's license as the package's own metadata states it, and it keeps the notice and license texts that those licenses ask a redistributor to keep.

The repository holds no third-party source code and no third-party binary file. One asset, the wordmark in `assets/logo-light.svg` and `assets/logo-dark.svg`, contains glyph outlines taken from a font (see [Fonts](#fonts)).

## How this file was made

On 2026-12-03 a script read the `License-Expression`, `License` and `Classifier` fields and the license files in the `.dist-info` directory of each package in `uv.lock`. The environment came from `uv sync --locked --group agents` on Linux x86-64 with Python 3.12.11. Four locked packages install only on other platforms; for those, the script read the PyPI metadata of the locked version. For the web viewer, it read `web/package-lock.json` plus the `package.json` and license files of each package in `web/node_modules` (`npm ci`, Node 22.20.0). When the metadata was loose (`BSD` without a clause count, `UNKNOWN`, a classifier alone, no field at all), the row says `LICENSE text` and states what the package's license file says.

Versions come from the lock files. `tests/test_notices.py` runs in the fast gate and fails when `uv.lock` or `web/package-lock.json` lists a package that this file lacks, or lists at another version. After a lock file changes, add or update the row and read the license from the package, never from memory.

## Points that need attention

- **The OCP wheel.** `cadquery-ocp-novtk` declares Apache-2.0 for its own code. It also carries the OCCT libraries (LGPL-2.1 with an exception) and 25 system libraries, and it ships no license text for any of them. One of the system libraries, `libfreeimage`, has the license tag "GPLv2 or GPLv3 or MPLv1.0" in the distribution package it came from. See [Open CASCADE Technology (OCCT)](#open-cascade-technology-occt).
- **MPL-2.0 packages.** `certifi` (runtime), `hypothesis` and `pathspec` (both dev) use MPL-2.0. ToleranceArena modifies none of them.
- **Packages with bundled components.** The `numpy` and `scipy` wheels bundle OpenBLAS (BSD-3-Clause), LAPACK (BSD-3-Clause-Open-MPI) and the GCC runtime library (GPL-3.0-or-later WITH GCC-exception-3.1), and `scipy` also bundles libquadmath (LGPL-2.1-or-later); their `LICENSE.txt` files say so. The `pillow` wheel bundles the image libraries in `pillow.libs` and covers them in its `LICENSE`. `sympy` carries an MIT-licensed `latex2sympy` copy, and `fonttools` ships a `LICENSE.external` file. The files in each package's `.dist-info` directory are the authority for those components.
- **`threejs-materials`.** This package, a dependency of `build123d` through `bd_materials`, installs about 86 MB of PBR texture presets under `pbr_properties/_assets`. Its preset definitions label 46 presets "CC0 1.0", 5 "MIT" or "MIT Public Domain" and 15 with an empty license string. The distribution declares Apache-2.0 as a whole. ToleranceArena's code imports neither `threejs_materials` nor `bd_materials`.

## Python packages

118 locked packages: 65 in group `runtime` (installed with the project), 43 in group `agents` (installed with `--group agents`, the Strands analyst) and 10 in group `dev` (test and lint tools; `uv sync` installs this group by default).

| Package | Version | Group | License | Evidence |
|---|---|---|---|---|
| annotated-types | 0.8.0 | runtime | MIT | License-Expression |
| anyio | 4.16.0 | agents | MIT | License-Expression |
| anytree | 2.13.0 | runtime | Apache-2.0 | License-Expression |
| ast-serialize | 0.13.1 | dev | MIT | License-Expression |
| asttokens | 3.0.2 | runtime | Apache-2.0 | License field ("Apache 2.0"); LICENSE text |
| attrs | 26.1.0 | agents | MIT | License-Expression |
| aws-bedrock-token-generator | 1.1.0 | agents | Apache-2.0 | License field |
| bd-materials | 0.2.6 | runtime | Apache-2.0 | License-Expression |
| boto3 | 1.44.13 | agents | Apache-2.0 | License field |
| botocore | 1.44.13 | agents | Apache-2.0 | License field |
| build123d | 0.13.0 | runtime | Apache-2.0 | License field |
| cadquery-ocp-novtk | 8.0.1.1.0 | runtime | Apache-2.0 (the wrapper; OCCT carries its own license, see the OCCT section) | License field |
| cadquery-ocp-proxy | 8.0.1.1.0 | runtime | Apache-2.0 | License field |
| certifi | 2026.11.20 | runtime | MPL-2.0 | License field ("MPL-2.0"); LICENSE text |
| cffi | 2.1.1 | agents | MIT-0 | License-Expression |
| charset-normalizer | 3.5.3 | runtime | MIT | License field |
| click | 8.5.1 | agents | BSD-3-Clause | License-Expression |
| cloudpickle | 3.1.3 | runtime | BSD-3-Clause | License-Expression |
| colorama | 0.4.6 | runtime | BSD-3-Clause | PyPI JSON: classifier BSD License; installs on Windows only |
| cryptography | 50.0.2 | agents | Apache-2.0 OR BSD-3-Clause | License-Expression |
| dataclasses-json | 0.6.7 | runtime | MIT | License field |
| deprecated | 3.0.1 | runtime | MIT | License-Expression |
| docstring-parser | 0.18.0 | agents | MIT | License field |
| executing | 2.3.0 | runtime | MIT | License field |
| ezdxf | 1.4.5 | runtime | MIT | LICENSE text (classifier: MIT License) |
| fonttools | 4.69.1 | runtime | MIT | License field; LICENSE.external covers bundled parts |
| h11 | 0.16.0 | agents | MIT | License field |
| httpcore | 1.0.9 | agents | BSD-3-Clause | License-Expression |
| httpcore2 | 2.16.2 | agents | BSD-3-Clause | License-Expression |
| httpx | 0.29.0 | agents | BSD-3-Clause | License-Expression |
| httpx2 | 2.16.2 | agents | BSD-3-Clause | License-Expression |
| httpx2-jsfetch | 1.0 | agents | BSD-3-Clause | PyPI JSON: license_expression; installs on Emscripten only |
| hypothesis | 6.170.23 | dev | MPL-2.0 | License-Expression |
| idna | 3.20 | runtime | BSD-3-Clause | License-Expression |
| iniconfig | 2.3.1 | dev | MIT | License-Expression |
| ipython | 9.19.1 | runtime | BSD-3-Clause | License-Expression |
| ipython-pygments-lexers | 1.1.1 | runtime | BSD-3-Clause | LICENSE text (classifier: BSD License) |
| jedi | 0.20.1 | runtime | MIT | License field |
| jiter | 0.19.0 | agents | MIT | License-Expression |
| jmespath | 1.1.0 | agents | MIT | License field |
| joblib | 1.6.0 | runtime | BSD-3-Clause | License-Expression |
| jsonschema | 4.26.0 | agents | MIT | License-Expression |
| jsonschema-specifications | 2025.9.1 | agents | MIT | License-Expression |
| lib3mf | 2.5.0 | runtime | BSD-3-Clause | LICENSE text (classifier: BSD License) |
| librt | 0.17.0 | dev | MIT | License-Expression |
| marshmallow | 3.26.2 | runtime | MIT | LICENSE text (classifier: MIT License) |
| matplotlib-inline | 0.2.2 | runtime | BSD-3-Clause | License-Expression |
| mcp | 2.3.0 | agents | MIT | License field |
| mcp-types | 2.3.0 | agents | MIT | License field |
| mpmath | 1.3.0 | runtime | BSD-3-Clause | LICENSE text (License field: "BSD") |
| mypy | 2.4.1 | dev | MIT | License-Expression |
| mypy-extensions | 1.2.0 | runtime | MIT | License-Expression |
| narwhals | 2.29.0 | runtime | MIT | License-Expression |
| numpy | 2.5.5 | runtime | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | License-Expression (the wheel ships one license file per bundled component) |
| ocp-gordon | 0.3.1 | runtime | Apache-2.0 | License-Expression |
| ocpsvg | 0.7.0 | runtime | Apache-2.0 | LICENSE text (the package declares no license field) |
| openai | 3.60.0 | agents | Apache-2.0 | License-Expression |
| opentelemetry-api | 1.45.2 | agents | Apache-2.0 | License-Expression |
| opentelemetry-instrumentation | 0.66b2 | agents | Apache-2.0 | License-Expression |
| opentelemetry-instrumentation-threading | 0.66b2 | agents | Apache-2.0 | License-Expression |
| opentelemetry-sdk | 1.45.2 | agents | Apache-2.0 | License-Expression |
| opentelemetry-semantic-conventions | 0.66b2 | agents | Apache-2.0 | License-Expression |
| packaging | 26.4 | runtime | Apache-2.0 OR BSD-2-Clause | License-Expression |
| parso | 0.8.7 | runtime | MIT | License field |
| pathspec | 1.1.1 | dev | MPL-2.0 | LICENSE text (classifier: Mozilla Public License 2.0) |
| pexpect | 4.9.0 | runtime | ISC | License field ("ISC license") |
| pillow | 13.0.0 | runtime | MIT-CMU, plus bundled components under other licenses | License-Expression; LICENSE text |
| platformdirs | 4.14.9 | runtime | MIT | License-Expression |
| pluggy | 1.7.0 | dev | MIT | License field |
| prompt-toolkit | 3.0.53 | runtime | BSD-3-Clause | LICENSE text (classifier: BSD License) |
| psutil | 7.2.2 | runtime | BSD-3-Clause | License field |
| ptyprocess | 0.7.0 | runtime | ISC | LICENSE text (License field: "UNKNOWN") |
| pure-eval | 0.2.4 | runtime | MIT | License field |
| py-lib3mf | 2.5.0 | runtime | Apache-2.0 | PyPI JSON: License field; installs on Linux aarch64 only |
| pycparser | 3.12 | agents | BSD-3-Clause | License-Expression |
| pydantic | 2.14.4 | runtime | MIT | License-Expression |
| pydantic-core | 2.50.5 | runtime | MIT | License-Expression |
| pygltflib | 1.16.5 | runtime | MIT | LICENSE text (classifier: MIT License) |
| pygments | 2.21.0 | runtime | BSD-2-Clause | License-Expression |
| pyjwt | 2.15.1 | agents | MIT | License-Expression |
| pyparsing | 3.3.3 | runtime | MIT | License-Expression |
| pytest | 9.2.0 | dev | MIT | License-Expression |
| python-dateutil | 2.9.0.post0 | agents | BSD-3-Clause and Apache-2.0 | LICENSE text (License field: "Dual License") |
| python-multipart | 0.0.34 | agents | Apache-2.0 | License-Expression |
| pywin32 | 312 | agents | PSF | PyPI JSON: License field; installs on Windows only |
| pyyaml | 6.0.4 | runtime | MIT | License field |
| referencing | 0.37.0 | agents | MIT | License-Expression |
| requests | 2.34.2 | runtime | Apache-2.0 | License field |
| rpds-py | 2026.9.1 | agents | MIT | License-Expression |
| ruff | 0.17.6 | dev | MIT | License-Expression |
| s3transfer | 0.19.3 | agents | Apache-2.0 | License field ("Apache License 2.0") |
| scikit-learn | 1.9.1 | runtime | BSD-3-Clause | License-Expression |
| scipy | 1.18.1 | runtime | BSD-3-Clause, plus bundled components under other licenses | LICENSE text (the License field holds the full text; classifier: BSD License) |
| six | 1.17.0 | agents | MIT | License field |
| sniffio | 1.3.1 | agents | MIT OR Apache-2.0 | License field |
| sortedcontainers | 2.4.0 | dev | Apache-2.0 | License field ("Apache 2.0"); LICENSE text |
| sse-starlette | 3.7.1 | agents | BSD-3-Clause | License-Expression |
| stack-data | 0.6.3 | runtime | MIT | License field |
| starlette | 1.10.0 | agents | BSD-3-Clause | License-Expression |
| strands-agents | 1.68.0 | agents | Apache-2.0 | License field |
| svgelements | 1.9.6 | runtime | MIT | License field |
| svgpathtools | 1.8.0 | runtime | MIT | License field |
| svgwrite | 1.4.3 | runtime | MIT | License field ("MIT License") |
| sympy | 1.14.0 | runtime | BSD-3-Clause, plus MIT for bundled components | LICENSE text (License field: "BSD") |
| threadpoolctl | 3.8.0 | runtime | BSD-3-Clause | License-Expression |
| threejs-materials | 1.2.5 | runtime | Apache-2.0 | License-Expression |
| traitlets | 5.16.1 | runtime | BSD-3-Clause | LICENSE text (the License field holds the license text) |
| trianglesolver | 1.2 | runtime | MIT | License field |
| truststore | 0.10.5 | agents | MIT | License-Expression |
| typing-extensions | 4.16.0 | runtime | PSF-2.0 | License-Expression |
| typing-inspect | 0.9.0 | runtime | MIT | License field |
| typing-inspection | 0.4.5 | runtime | MIT | License-Expression |
| urllib3 | 2.8.0 | runtime | MIT | License-Expression |
| uvicorn | 0.54.0 | agents | BSD-3-Clause | License-Expression |
| watchdog | 6.0.0 | agents | Apache-2.0 | License field |
| wcwidth | 0.9.5 | runtime | MIT | LICENSE text (classifier: MIT License) |
| webcolors | 24.8.0 | runtime | BSD-3-Clause | License field |
| wrapt | 2.5.2 | runtime | BSD-2-Clause | License-Expression |

`colorama` and `pywin32` install on Windows, `httpx2-jsfetch` on Emscripten and `py-lib3mf` on Linux aarch64. This file lists them because the lock file does.

## Apache-2.0 NOTICE files

Seven locked packages ship an Apache-2.0 NOTICE file in their wheel. Each text below is that file, copied without change. The build123d text contains an en dash and the botocore text lists the licenses of the code it vendors; both stay as shipped. Section 4(d) of the Apache License 2.0 asks anyone who distributes a work that includes a NOTICE file to keep its attribution notices. ToleranceArena redistributes none of these packages. A container image or an archive built from this repository would, and it needs these notices.

### aws-bedrock-token-generator 1.1.0

File: `licenses/NOTICE` in the wheel's `.dist-info` directory.

```text
Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
```

### boto3 1.44.13

File: `NOTICE` in the wheel's `.dist-info` directory.

```text
boto3
Copyright 2013-2017 Amazon.com, Inc. or its affiliates. All Rights Reserved.
```

### botocore 1.44.13

File: `NOTICE` in the wheel's `.dist-info` directory.

```text
Botocore
Copyright 2012-2022 Amazon.com, Inc. or its affiliates. All Rights Reserved.

----

Botocore includes vendorized parts of the requests python library for backwards compatibility.

Requests License
================

Copyright 2013 Kenneth Reitz

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at

       http://www.apache.org/licenses/LICENSE-2.0

   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.

Botocore includes vendorized parts of the urllib3 library for backwards compatibility.

Urllib3 License
===============

This is the MIT license: http://www.opensource.org/licenses/mit-license.php

Copyright 2008-2011 Andrey Petrov and contributors (see CONTRIBUTORS.txt),
Modifications copyright 2012 Kenneth Reitz.

Permission is hereby granted, free of charge, to any person obtaining a copy of this
software and associated documentation files (the "Software"), to deal in the Software
without restriction, including without limitation the rights to use, copy, modify, merge,
publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons
to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or
substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED,
INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR
PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE
FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
DEALINGS IN THE SOFTWARE.

Bundle of CA Root Certificates
==============================

***** BEGIN LICENSE BLOCK *****
This Source Code Form is subject to the terms of the
Mozilla Public License, v. 2.0. If a copy of the MPL
was not distributed with this file, You can obtain
one at http://mozilla.org/MPL/2.0/.

***** END LICENSE BLOCK *****
```

### build123d 0.13.0

File: `licenses/NOTICE` in the wheel's `.dist-info` directory.

```text
build123d
Copyright (c) 2022–2025 The build123d Contributors

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at:

    http://www.apache.org/licenses/LICENSE-2.0

-------------------------------------------------------------------------------

This project was originally derived from portions of the CadQuery codebase
(https://github.com/CadQuery/cadquery) but has since been extensively
refactored and restructured into an independent system.
CadQuery is licensed under the Apache License, Version 2.0.
```

### requests 2.34.2

File: `licenses/NOTICE` in the wheel's `.dist-info` directory.

```text
Requests
Copyright 2019 Kenneth Reitz
```

### s3transfer 0.19.3

File: `NOTICE.txt` in the wheel's `.dist-info` directory.

```text
s3transfer
Copyright 2016 Amazon.com, Inc. or its affiliates. All Rights Reserved.
```

### strands-agents 1.68.0

File: `licenses/NOTICE` in the wheel's `.dist-info` directory.

```text
Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
```


## Open CASCADE Technology (OCCT)

ToleranceArena measures every clearance with the OCCT kernel. The kernel reaches the project through the `cadquery-ocp-novtk` wheel (version 8.0.1.1.0, pinned in `pyproject.toml` and `uv.lock`), which `build123d` and the project's own code import as the `OCP` module. The measurements in this repository use facilities that Open CASCADE Technology provides (`BRepExtrema_DistShapeShape`, through OCP and build123d).

### What the wheel says

The wheel's `METADATA` file reads:

```text
Summary: Python wrapper for Open CASCADE Technology 3D geometry library based on the official CadQuery/OCP sources (no VTK support)
License: Apache-2.0
```

Its `.dist-info` directory holds no license file and no NOTICE file. It holds `sboms/auditwheel.cdx.json`, a CycloneDX list that `auditwheel` 6.8.2 wrote when it copied system libraries into the wheel. The wheel's `cadquery_ocp_novtk.libs` directory holds 76 shared libraries: 51 OCCT libraries (`libTK*.so.8.0.1`, OCCT 8.0.1) and 25 system libraries.

### The OCCT license

The OCCT repository states in its `README.md` at tag `V8_0_1`, the version of the wheel's libraries:

```text
Open CASCADE Technology is free software; you can redistribute it and/or modify it under the terms of the GNU Lesser General Public License version 2.1 as published by the Free Software Foundation, with a special exception defined in the file `OCCT_LGPL_EXCEPTION.txt`. Consult the file `LICENSE_LGPL_21.txt` included in the OCCT distribution for the complete text of the license.
```

The file `OCCT_LGPL_EXCEPTION.txt` at the same tag reads, in full:

```text
Open CASCADE exception (version 1.0) to GNU LGPL version 2.1.

The object code (i.e. not a source) form of a "work that uses the Library"
can incorporate material from a header file that is part of the Library.
As a special exception to the GNU Lesser General Public License version 2.1,
you may distribute such object code incorporating material from header files
provided with the Open CASCADE Technology libraries (including code of CDL
generic classes) under terms of your choice, provided that you give
prominent notice in supporting documentation to this code that it makes use
of or is based on facilities provided by the Open CASCADE Technology software.
```

The complete LGPL-2.1 text is the file `LICENSE_LGPL_21.txt` at <https://github.com/Open-Cascade-SAS/OCCT/blob/V8_0_1/LICENSE_LGPL_21.txt>. The README also names a commercial OCCT license as an alternative. ToleranceArena uses none.

### What this means for ToleranceArena

ToleranceArena does not copy, modify or compile OCCT. The repository holds no OCCT source and no OCCT binary. `uv sync --locked` downloads the unmodified wheel from PyPI, and the `OCP` module loads the OCCT shared libraries from that wheel when the program runs. That is dynamic use of an unmodified LGPL-2.1 library. The LGPL-2.1 lets an application under another license use a library this way, so ToleranceArena stays under the EUPL-1.2, and anyone can replace the library with another build. The project pins one wheel because it measured its 1e-5 mm oracle tolerance on one kernel build (`docs/progress.md`); a replacement build needs that measurement repeated. This paragraph records the project's reading of the license. It is not legal advice.

Anyone who ships the wheel inside a container image, an archive or an installer becomes a distributor of the OCCT libraries and of the system libraries below. That distributor carries the LGPL-2.1 duties, including a copy of the license and the prominent notice that the exception above asks for.

### System libraries inside the wheel

The SBOM names the packages below as AlmaLinux 8 packages. The wheel ships no license text for them. The License column gives the tag that the distribution's own package metadata states for that exact version, read on 2026-12-03 from the `primary.xml` file of the repository in the Repository column (`fmt`, `freeimage` and `jxrlib` come from EPEL 8, the rest from AlmaLinux BaseOS or AppStream). The distribution makes that claim, not the wheel. `libtiff.so.5.3.0` also sits in `cadquery_ocp_novtk.libs`, and the SBOM names no libtiff package.

| Package | Version | Repository | License tag |
|---|---|---|---|
| LibRaw | 0.19.5-6.el8_10 | AppStream | BSD-3-Clause and (CDDL-1.0 or LGPL-2.1-only) |
| OpenEXR-libs | 2.2.0-12.el8_10.1 | AppStream | BSD |
| bzip2-libs | 1.0.6-28.el8_10 | BaseOS | BSD |
| fmt | 6.2.1-1.el8 | EPEL 8 | BSD |
| fontconfig | 2.13.1-4.el8 | BaseOS | MIT and Public Domain and UCD |
| freeimage | 3.17.0-5.el8 | EPEL 8 | GPLv2 or GPLv3 or MPLv1.0 |
| freetype | 2.9.1-10.el8_10 | BaseOS | (FTL or GPLv2+) and BSD and MIT and Public Domain and zlib with acknowledgement |
| ilmbase | 2.2.0-13.el8 | AppStream | BSD |
| jasper-libs | 2.0.14-6.el8_10 | AppStream | JasPer |
| jxrlib | 1.1-1.el8 | EPEL 8 | BSD |
| lcms2 | 2.9-2.el8 | AppStream | MIT |
| libgomp | 8.5.0-29.el8_10.alma.1 | BaseOS | GPLv3+ and GPLv3+ with exceptions and GPLv2+ with exceptions and LGPLv2+ and BSD |
| libjpeg-turbo | 1.5.3-14.el8_10 | AppStream | IJG |
| libpng | 1.6.34-11.el8_10 | BaseOS | zlib |
| libuuid | 2.32.1-48.el8_10 | BaseOS | BSD |
| libwebp | 1.0.0-11.el8_10 | AppStream | BSD |
| openjpeg2 | 2.4.0-5.el8 | AppStream | BSD and MIT |
| xz-libs | 5.2.4-4.el8_6 | BaseOS | Public Domain |

## Web viewer packages

The viewer under `web/` is a static React, TypeScript and Three.js app. The table lists the 47 locked runtime packages, with a nested copy listed under its own version. The 127 packages that `web/package-lock.json` marks `dev` (Vite, Vitest, TypeScript, the testing libraries and their dependencies) do not ship in the built viewer and have no row. Every license below comes from the `license` field of both the lock file and the package's `package.json`, and the two agree for every row.

| Package | Version | License | License files in the package |
|---|---|---|---|
| @babel/runtime | 7.29.17 | MIT | LICENSE |
| @cloudscape-design/collection-hooks | 1.0.111 | Apache-2.0 | LICENSE, NOTICE |
| @cloudscape-design/component-toolkit | 1.0.0-beta.197 | Apache-2.0 | LICENSE, NOTICE |
| weekstart | 2.0.0 | MIT | LICENSE |
| @cloudscape-design/components | 3.0.1419 | Apache-2.0 | LICENSE, NOTICE, THIRD-PARTY-LICENSES |
| @cloudscape-design/global-styles | 1.0.72 | Apache-2.0 | LICENSE, NOTICE, THIRD-PARTY-LICENSES.txt |
| @cloudscape-design/test-utils-core | 1.0.98 | Apache-2.0 | LICENSE, NOTICE |
| @cloudscape-design/theming-runtime | 1.0.140 | Apache-2.0 | LICENSE, NOTICE |
| @dnd-kit/accessibility | 3.1.1 | MIT | LICENSE |
| @dnd-kit/core | 6.3.1 | MIT | LICENSE |
| @dnd-kit/sortable | 7.0.2 | MIT | LICENSE |
| @dnd-kit/utilities | 3.2.2 | MIT | LICENSE |
| @fontsource/ibm-plex-mono | 5.3.0 | OFL-1.1 | LICENSE |
| @fontsource/ibm-plex-sans | 5.3.0 | OFL-1.1 | LICENSE |
| @formatjs/ecma402-abstract | 2.3.6 | MIT | LICENSE.md |
| @formatjs/fast-memoize | 2.2.7 | MIT | LICENSE.md |
| @formatjs/icu-messageformat-parser | 2.11.4 | MIT | LICENSE.md |
| @formatjs/icu-skeleton-parser | 1.8.16 | MIT | LICENSE.md |
| @formatjs/intl-localematcher | 0.6.2 | MIT | LICENSE.md |
| @material/material-color-utilities | 0.3.0 | Apache-2.0 | LICENSE |
| ace-builds | 1.45.2 | BSD-3-Clause | LICENSE |
| clsx | 1.2.1 | MIT | license |
| css-selector-tokenizer | 0.8.0 | MIT | LICENSE |
| css.escape | 1.5.1 | MIT | LICENSE-MIT.txt |
| cssesc | 3.0.0 | MIT | LICENSE-MIT.txt |
| csstype | 3.2.4 | MIT | LICENSE |
| d3-path | 1.0.9 | BSD-3-Clause | LICENSE |
| d3-shape | 1.3.7 | BSD-3-Clause | LICENSE |
| date-fns | 2.30.0 | MIT | LICENSE.md |
| decimal.js | 10.6.0 | MIT | LICENCE.md |
| dom-helpers | 5.2.1 | MIT | LICENSE |
| fastparse | 1.1.2 | MIT | LICENSE |
| intl-messageformat | 10.7.18 | BSD-3-Clause | LICENSE.md |
| js-tokens | 4.0.0 | MIT | LICENSE |
| loose-envify | 1.4.0 | MIT | LICENSE |
| mnth | 2.0.0 | MIT | license.md |
| object-assign | 4.1.1 | MIT | license |
| prop-types | 15.8.1 | MIT | LICENSE |
| react-is | 16.13.1 | MIT | LICENSE |
| react | 19.3.1 | MIT | LICENSE |
| react-dom | 19.3.1 | MIT | LICENSE |
| react-is | 18.3.1 | MIT | LICENSE |
| react-transition-group | 4.4.5 | BSD-3-Clause | LICENSE |
| scheduler | 0.28.0 | MIT | LICENSE |
| three | 0.187.0 | MIT | LICENSE |
| tslib | 2.9.1 | 0BSD | CopyrightNotice.txt, LICENSE.txt |
| weekstart | 1.1.0 | MIT | LICENSE |

### Cloudscape NOTICE files

The six `@cloudscape-design/*` packages are Apache-2.0 and ship these NOTICE texts, copied without change.

NOTICE of `@cloudscape-design/components`:

```text
@cloudscape-design/components
Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. 
```

NOTICE of `@cloudscape-design/collection-hooks`, `@cloudscape-design/global-styles`, `@cloudscape-design/test-utils-core`, `@cloudscape-design/theming-runtime`:

```text
Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
```

NOTICE of `@cloudscape-design/component-toolkit`:

```text
@cloudscape-design/component-toolkit
Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved. 
```


### Components inside Cloudscape

`@cloudscape-design/components` ships `THIRD-PARTY-LICENSES`. It names the code that the package includes: d3-array 3.2.0, internmap 2.0.3, d3-scale 4.0.2, d3-color 3.1.0, d3-interpolate 3.0.1, d3-format 3.1.0, d3-time 3.0.0 and d3-time-format 4.1.0 (all ISC), `dnd-kit/core` 6.0.8 and react-keyed-flatten-children 3.2.0 (both MIT), and a scrollbar-width snippet by David Walsh (MIT). `@cloudscape-design/global-styles` ships `THIRD-PARTY-LICENSES.txt`. It names normalize.css 8.0.1 (MIT) and Noto Fonts 2.000 (OFL-1.1). The full texts are in those two files inside the installed packages.

## Fonts

| Font | Where it appears | License | Copyright line in the package |
|---|---|---|---|
| IBM Plex Sans 5.3.0 (`@fontsource/ibm-plex-sans`) | The viewer imports the 400, 500 and 600 weights in `web/src/main.tsx`, and the Vite build copies the font files into `web/dist`. The font files are not in the repository. | OFL-1.1 | Copyright 2019 IBM Corp. All rights reserved. (the package's `LICENSE` repeats this line for its font file) |
| IBM Plex Mono 5.3.0 (`@fontsource/ibm-plex-mono`) | The viewer imports the 400 weight in `web/src/main.tsx`. The font files are not in the repository. | OFL-1.1 | Copyright 2017 IBM Corp. All rights reserved. (the package's `LICENSE` repeats this line for each font file it lists) |
| Inter Display | `assets/logo-light.svg` and `assets/logo-dark.svg` hold the wordmark as outline paths that `scripts/make_brand.py` read from the Debian package `fonts-inter`. The font files are not in the repository. | OFL-1.1 | The Debian copyright file of `fonts-inter` reads "Copyright: 2016-2023 The Inter Project Authors" and "License: OFL-1.1 and Apache-2.0" |

The two Plex packages ship the same license text after their first line. The text below is the `LICENSE` file of `@fontsource/ibm-plex-sans`, copied without change from the line after its copyright line. The Plex Mono file differs only in its copyright line.

```text
This Font Software is licensed under the SIL Open Font License, Version 1.1.
This license is copied below, and is also available with a FAQ at:
http://scripts.sil.org/OFL


-----------------------------------------------------------
SIL OPEN FONT LICENSE Version 1.1 - 26 February 2007
-----------------------------------------------------------

PREAMBLE
The goals of the Open Font License (OFL) are to stimulate worldwide
development of collaborative font projects, to support the font creation
efforts of academic and linguistic communities, and to provide a free and
open framework in which fonts may be shared and improved in partnership
with others.

The OFL allows the licensed fonts to be used, studied, modified and
redistributed freely as long as they are not sold by themselves. The
fonts, including any derivative works, can be bundled, embedded,
redistributed and/or sold with any software provided that any reserved
names are not used by derivative works. The fonts and derivatives,
however, cannot be released under any other type of license. The
requirement for fonts to remain under this license does not apply
to any document created using the fonts or their derivatives.

DEFINITIONS
"Font Software" refers to the set of files released by the Copyright
Holder(s) under this license and clearly marked as such. This may
include source files, build scripts and documentation.

"Reserved Font Name" refers to any names specified as such after the
copyright statement(s).

"Original Version" refers to the collection of Font Software components as
distributed by the Copyright Holder(s).

"Modified Version" refers to any derivative made by adding to, deleting,
or substituting -- in part or in whole -- any of the components of the
Original Version, by changing formats or by porting the Font Software to a
new environment.

"Author" refers to any designer, engineer, programmer, technical
writer or other person who contributed to the Font Software.

PERMISSION & CONDITIONS
Permission is hereby granted, free of charge, to any person obtaining
a copy of the Font Software, to use, study, copy, merge, embed, modify,
redistribute, and sell modified and unmodified copies of the Font
Software, subject to the following conditions:

1) Neither the Font Software nor any of its individual components,
in Original or Modified Versions, may be sold by itself.

2) Original or Modified Versions of the Font Software may be bundled,
redistributed and/or sold with any software, provided that each copy
contains the above copyright notice and this license. These can be
included either as stand-alone text files, human-readable headers or
in the appropriate machine-readable metadata fields within text or
binary files as long as those fields can be easily viewed by the user.

3) No Modified Version of the Font Software may use the Reserved Font
Name(s) unless explicit written permission is granted by the corresponding
Copyright Holder. This restriction only applies to the primary font name as
presented to the users.

4) The name(s) of the Copyright Holder(s) or the Author(s) of the Font
Software shall not be used to promote, endorse or advertise any
Modified Version, except to acknowledge the contribution(s) of the
Copyright Holder(s) and the Author(s) or with their explicit written
permission.

5) The Font Software, modified or unmodified, in part or in whole,
must be distributed entirely under this license, and must not be
distributed under any other license. The requirement for fonts to
remain under this license does not apply to any document created
using the Font Software.

TERMINATION
This license becomes null and void if any of the above conditions are
not met.

DISCLAIMER
THE FONT SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO ANY WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT
OF COPYRIGHT, PATENT, TRADEMARK, OR OTHER RIGHT. IN NO EVENT SHALL THE
COPYRIGHT HOLDER BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
INCLUDING ANY GENERAL, SPECIAL, INDIRECT, INCIDENTAL, OR CONSEQUENTIAL
DAMAGES, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF THE USE OR INABILITY TO USE THE FONT SOFTWARE OR FROM
OTHER DEALINGS IN THE FONT SOFTWARE.
```

The coverage figures in `assets/` name IBM Plex in their `font-family` attributes and embed no font.

## Design references

`.kiro/steering/design.md` says it distills rules from the `design-taste` skill (commit `3218793173ba67d88840296a45b0aec189d0a224`, "MIT AND Apache-2.0") and from the Cloudscape documentation. The file states those rules in the project's own words. No file from either source is in the repository. Cloudscape itself is a dependency and appears in the table above.
