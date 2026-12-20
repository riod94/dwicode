# Benchmark runs (Harbor)

The runtime in `src/dwicode/runtime/` is standard-library Python that runs on 3.9, so it can be copied into a task
container as it is. `dwicode.integrations.harbor:DwicodeAgent` is the Harbor adapter.

Harbor is not a dependency of Dwicode; install it next to Dwicode in the environment that runs the benchmark
(it needs Python 3.12 or later):

```bash
pip install git+https://github.com/riod94/dwicode harbor
harbor run -p tasks/<task> -a dwicode.integrations.harbor:DwicodeAgent -m gpt-6-astra \
  --ak reasoning_effort=high --ak api_base=http://<proxy>/v1
```

`api_base` includes `/v1`.

The adapter fixes a few settings so that runs are comparable with each other:

- one JSON response per request (no streaming) and no `prompt_cache_key`;
- the API key from the environment (`auth=api_key`), never a ChatGPT sign-in;
- flat prices for the cost in the model's status line ($10 / $1 / $50 per million input / cached input / output
  tokens), whatever the built-in price table says.

A benchmark session has no context window recorded, so the status line shows the context size without `/ <window>`.
