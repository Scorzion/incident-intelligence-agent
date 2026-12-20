# Third-party software and services

Python dependencies are pinned in [uv.lock](uv.lock). Runtime, development, and build dependencies retain their upstream license and notices.

| Dependency | Role | License |
| --- | --- | --- |
| [Pydantic](https://github.com/pydantic/pydantic), [pydantic-core](https://github.com/pydantic/pydantic-core) | Typed validation | MIT |
| [SQLGlot](https://github.com/tobymao/sqlglot) | SQL parsing and serialization | MIT |
| [pytest](https://github.com/pytest-dev/pytest), [pluggy](https://github.com/pytest-dev/pluggy), [iniconfig](https://github.com/pytest-dev/iniconfig) | Tests and test discovery | MIT |
| [jsonschema](https://github.com/python-jsonschema/jsonschema), [jsonschema-specifications](https://github.com/python-jsonschema/jsonschema-specifications), [referencing](https://github.com/python-jsonschema/referencing), [rpds-py](https://github.com/crate-py/rpds), [attrs](https://github.com/python-attrs/attrs) | JSON Schema testing | MIT |
| [annotated-types](https://github.com/annotated-types/annotated-types), [typing-inspection](https://github.com/pydantic/typing-inspection) | Pydantic type support | MIT |
| [typing-extensions](https://github.com/python/typing_extensions) | Typing backports | PSF-2.0 |
| [packaging](https://github.com/pypa/packaging) | Version metadata | Apache-2.0 OR BSD-2-Clause |
| [Pygments](https://github.com/pygments/pygments) | Test output | BSD-2-Clause |
| [colorama](https://github.com/tartley/colorama) | Platform-specific test output | BSD-3-Clause |
| [setuptools](https://github.com/pypa/setuptools) | Build backend | MIT |
| [uv](https://github.com/astral-sh/uv) | Environment and dependency management | Apache-2.0 OR MIT |
| [Git](https://git-scm.com/about/free-and-open-source) | Read-only evidence adapter and lab fixture generation | GPL-2.0-only |
| [Python](https://docs.python.org/3/license.html) and [SQLite](https://sqlite.org/copyright.html) | Runtime and snapshot reader | PSF-2.0 and public domain |

The default mock and all lab incidents are original project code and synthetic data. The optional OpenAI model is used through its API under the provider terms. The optional GCP connectors use Google Cloud APIs under the operators' account terms. Neither service is needed for the offline demo or evaluation.
