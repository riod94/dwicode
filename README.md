<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme-header-dark.svg?v=dwicode-2">
    <img src="docs/assets/readme-header-light.svg?v=dwicode-2" alt="Dwicode. Give the model a freehand!" width="640">
  </picture>
</p>

<p align="center">
  <a href="pyproject.toml"><img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10+-D43DD0?style=for-the-badge&logo=python&logoColor=white&labelColor=0B0B0C"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-3A78FF?style=for-the-badge&labelColor=0B0B0C"></a>
</p>

# Dwicode

**An agent harness that leaves the decisions to the model.**

Dwicode is a fork of [FreeHand](https://github.com/microsoft/FreeHand) by Microsoft Research (MIT). It gives a
frontier model a runtime description of about 200 words, `bash`, an `agent` tool that starts a subagent when the
model asks for one, and control over its own context. The paper and the benchmark results behind that design
describe FreeHand; they have not been re-run for this fork ([Upstream](#upstream)).

**Use it with a frontier model.** Dwicode leaves the decisions to the model, so it pays off when the model can make
them well: with weaker models, traditional harnesses still do better.

[Quick start](#quick-start) · [Usage](docs/usage.md) · [Gateways](docs/gateway.md) · [Security](docs/security.md) ·
[Changelog](CHANGELOG.md)

> Alpha. **Dwicode has no sandbox:** the model's commands run with your permissions and nothing asks first. Use a
> container or VM for code you do not trust ([how](docs/container.md)), and read the
> [security model](docs/security.md).

## Install

Supported platforms: **macOS and Linux**. The CLI and web interface also run in Linux under WSL2.
**Native Windows: coming soon.** Desktop builds target macOS (Apple Silicon and Intel) and Linux (x64);
see [desktop/README.md](desktop/README.md) for build details.

Dwicode is not published on PyPI yet. Install it from a checkout:

```bash
git clone https://github.com/riod94/dwicode.git && cd dwicode
sh install.sh
```

The script installs [uv](https://docs.astral.sh/uv/) if it is missing, then Dwicode with its own Python 3.12. If you
already have uv, the same thing is `uv tool install --python 3.12 .`. Run the script again to upgrade; later, `dwicode update` does the same with whichever tool installed
Dwicode. To work on
Dwicode itself, see [Development](#development).

## Quick start

### Terminal

```bash
dwicode login            # Continue with ChatGPT (Plus or Pro); or an API key: dwicode login openai | anthropic
cd your/project
dwicode                  # interactive session in this directory
dwicode -c               # continue the last session here
dwicode -p "fix the failing test"   # headless: activity on stderr, the final summary on stdout
dwicode web              # the same sessions in a browser window
```

Every command, key, slash command and setting is in [docs/usage.md](docs/usage.md) and
[docs/config.md](docs/config.md).

### Desktop app (beta)

The desktop app is optional. It puts files, changes, Git and a terminal next to the conversation, and shares its
sessions and settings with the terminal, so a session started in one continues in the other. Installers are not
published for this fork yet; build it from source (Node 22.12 or later, and `dwicode` from [Install](#install)):

```bash
git clone https://github.com/riod94/dwicode.git && cd dwicode/desktop
npm install
npm run app        # builds desktop/dist/mac-arm64/Dwicode.app; `npm start` runs it without building
```

Sign in from the app, or with `dwicode login`. More in [desktop/README.md](desktop/README.md),
[docs/web-ui.md](docs/web-ui.md) and [docs/workbench.md](docs/workbench.md).

## The idea

The Bitter Lesson holds that knowledge built into AI systems helps at first and is eventually outgrown by general
methods. Mainstream harnesses build in a great deal: prompts prescribe how to approach a task, tool suites and
timeouts fix how to act, and threshold compaction decides what to remember, all before the model has seen the task.
For weaker models these presets are a crutch; for frontier models they become a cage. Dwicode follows one rule:
**give the model a shell, its own memory, and a meter, and let it decide everything else.**

| Decision | Typical harness | Dwicode |
|---|---|---|
| How to approach the task (strategy) | rules, workflows and reminders in a long system prompt | a purely descriptive runtime prompt, with no rules |
| What tools to use (execution) | dozens of pre-designed tools | `bash`, plus an `agent` tool that starts a subagent for a task that deserves a context of its own |
| How long a command runs (execution) | fixed timeouts and poll intervals | the model sets each command's timeout and can run jobs detached |
| What stays in context (memory) | automatic compaction at a fixed threshold | the model manages its own context at runtime |

The `agent` tool decides nothing by itself: a subagent starts only when the model calls it, with the task the
model writes. It gets `bash` alone, no part of the conversation, and returns one reply; several calls in one
response run at the same time.

Automatic compaction is still available as an option and is off by default. If you prefer it, turn it on in
**Settings → Context** or in `config.json`; see [docs/config.md](docs/config.md#optional-context-compaction).
While it is off, a last-resort fallback summarizes only when the context would no longer fit the model's window, so
a small model does not end its turn there.
Its implementation is adapted from [pi](https://github.com/badlogic/pi-mono).

Before the task begins the model sees a short runtime prompt and two tools, `bash` and `agent`. After every turn it
also sees its own meter:
context size, tokens (with the cached share), cost and elapsed time.

The model-facing side stays this small on purpose. The human-facing side is complete: the desktop app (beta), a
browser interface (`dwicode web`) and a terminal interface, with streaming Markdown, interrupt, sessions and resume,
per-turn undo, model switching, cost and context display, and HTML export.
[`dwicode acp`](docs/acp.md) also exposes the same agent over ACP v1 for editors and other local clients.

## Models and providers

| Provider | How to sign in |
|---|---|
| OpenAI (default) | `dwicode login`, with a ChatGPT Plus or Pro plan, or `dwicode login openai` with an API key |
| Anthropic | `dwicode login anthropic`, then `dwicode --provider anthropic` |
| GitHub Copilot (experimental) | [Install the optional SDK](docs/copilot.md), then `dwicode login copilot` |
| Amazon Bedrock | `dwicode login bedrock` (Claude) or `dwicode login bedrock-openai`, with a Bedrock API key and a region |
| Azure OpenAI, Claude in Microsoft Foundry | `dwicode login azure` or `dwicode login azure-claude`, with an API key, the resource and the deployment |
| Google Vertex AI | `pip install '.[vertex]'` and `gcloud auth application-default login`, then `dwicode login vertex` (Gemini) or `dwicode login vertex-claude`, with the project |
| Any OpenAI-compatible Chat Completions API | `dwicode --provider openai-chat --api-base <url> --api-key-env <VAR>` |
| A gateway such as LiteLLM, for GPT, Claude and Gemini behind one key | [docs/gateway.md](docs/gateway.md) |

`/model` switches the model, and the provider with it, in a running session.

## Security

Dwicode is a local tool that acts with your permissions. It has no sandbox and no approval prompt: you draw the
boundary around Dwicode, and inside it every decision is the model's.

- Commands run as you, with your files, network, credentials and environment variables.
- For code you do not trust, use a container or VM: [docs/container.md](docs/container.md).
- Repository content is untrusted input. `AGENTS.md` and project skills load only in folders you have trusted.
- No telemetry. Dwicode talks only to the model service and MCP servers you configure (in the web and desktop
  interfaces, public web links in replies also load site favicons from Google's favicon service; see
  [docs/security.md](docs/security.md)).

The full model, including undo, local files and the browser interface, is in [docs/security.md](docs/security.md). To
report a vulnerability, see [SECURITY.md](SECURITY.md).

## Development

```bash
git clone https://github.com/riod94/dwicode.git && cd dwicode
uv sync --extra dev
uv run pyflakes src tests
uv run pytest -q
```

The code layout and the rules for a change are in [CONTRIBUTING.md](CONTRIBUTING.md) and [AGENTS.md](AGENTS.md).

## Upstream

Dwicode is a fork of [FreeHand](https://github.com/microsoft/FreeHand), released by Microsoft Research under the MIT
license; the original copyright notice is kept in [LICENSE](LICENSE). The paper,
[*Freehand: The Bitter Lesson Comes to Agent Harnesses*](https://arxiv.org/abs/2612.02442), reports FreeHand's
results on five benchmarks. Those numbers describe FreeHand and have not been re-run for this fork. Upstream's
translated READMEs are in the [FreeHand repository](https://github.com/microsoft/FreeHand).

## Contributing

This project welcomes contributions and suggestions. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Citation

If Dwicode is useful in your research, please cite the upstream paper:

```bibtex
@article{zeng2026freehand,
  title  = {Freehand: The Bitter Lesson Comes to Agent Harnesses},
  author = {Zeng, Zezi and Zhao, Yuke and Tian, Muzhao and Yang, Yifan and Dai, Qi and Liu, Bei and Qiu, Kai
            and Luo, Zhaoxin and Li, Ji and Fu, Rao and Castro, Carlos and Fu, Shengyu and Zhuang, Bohan
            and Zhu, Jihua and Luo, Chong},
  journal = {arXiv preprint arXiv:2612.02442},
  year   = {2026}
}
```

## Trademarks

This project may contain trademarks or logos for projects, products, or services. Authorized use of Microsoft
trademarks or logos is subject to and must follow
[Microsoft's Trademark & Brand Guidelines](https://www.microsoft.com/legal/intellectualproperty/trademarks/usage/general).
Use of Microsoft trademarks or logos in modified versions of this project must not cause confusion or imply Microsoft
sponsorship. Any use of third-party trademarks or logos are subject to those third-party's policies.

Dwicode is not affiliated with or endorsed by Microsoft, OpenAI, Anthropic or Google. ChatGPT, Codex, Claude,
Claude Code, Gemini and Gemini CLI are trademarks of their owners and are named here only to describe compatibility.

## License

MIT. See [LICENSE](LICENSE).
