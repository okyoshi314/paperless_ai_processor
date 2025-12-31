# Paperless AI Processor

A modular Python framework for running AI processing on Paperless-ngx documents based on tag conventions.

## Tag Convention

Use tags that follow this pattern:

```
ai-task/{provider}/{task}
```

Examples:

- `ai-task/local/extract-date`
- `ai-task/infomaniak/summarize`
- `ai-task/openai/keywords`

## Template Documents

Create a dummy document in Paperless-ngx and set it up as a template:

- Document type: `ai-template` (configurable)
- Tags: one or more `ai-task/{provider}/{task}` tags
- Custom fields:
  - `ai_model`: model identifier such as `local-default` (optional)
  - `ai_mapping`: JSON mapping for output fields (optional)
  - `ai_options_1`: JSON options (optional)

Put the prompt text in the template document content (required).

When processing a real document, the prompt sent to the provider is:

```
{template_content}

{document.content}
```

### Example Template Setup

1) Create a document type named `ai-template`.
2) Upload a small text file as a new document.
3) Set the document type to `ai-template`.
4) Add a tag like `ai-task/local/extract-date`.
5) Set custom fields:
   - `ai_model` = `local-default`
   - `ai_mapping` = `{"fields":{"document_date":"document_date_test"}}`
   - `ai_options_1` = `{"clip":{"head":1200,"tail":800},"n_predict":128,"overwrite_fields":{"document_date_test":false}}`
6) Put the prompt in the document content.

### Options JSON

Use `ai_options_1` to pass small per-task options:

```
{"clip":{"head":1200,"tail":800},"n_predict":128,"overwrite_fields":{"document_date_test":false}}
```

- If `clip` is omitted or `head`/`tail` are `0`, the full document is used.
- `head` takes the first N characters, `tail` takes the last N characters.
- `overwrite_fields` controls per-field overwrite behavior (defaults to `false`).

## Write-Back Behavior

When `ai_mapping` is set, the processor will parse the AI JSON output and update
the mapped fields in Paperless. The mapping format is:

```
{"fields":{"<ai_output_key>":"<paperless_field_name>"}}
```

Example:

```
{"fields":{"document_date":"created_date"}}
```

Meaning:
- AI output must contain `document_date`
- The value is written to the Paperless field `created_date` (this is the document date field in the Paperless API)

Updates are only applied if the target field is empty (unless overridden in options).
If the technical user lacks permissions, the update will fail and the error is logged.

After a document is processed, the `ai-task/...` tag is removed so it won't be
reprocessed on the next cron run. If the AI output is invalid JSON or the update
fails due to permissions, the tag is kept for retry.

## Quick Start

1) Copy the example config and fill it in:

```
cp config.example.toml config.toml
```

2) Create the virtual environment and install requirements:

```
make install
```

3) Run the processor:

```
make run-debug
```

## Cron Safety

The CLI uses a lock file to prevent overlapping runs (default: `logs/paperless-ai.lock`).
If a previous run is still active, the new run exits cleanly.

## Cron Example (Every Minute)

```
* * * * * cd /data/paperless-ai/app && .venv/bin/python -m paperless_ai_processor.cli --config config.toml --log-file logs/paperless-ai.log run
```

## Cron Example (Quiet When Idle)

```
* * * * * cd /data/paperless-ai/app && .venv/bin/python -m paperless_ai_processor.cli --config config.toml --log-file logs/paperless-ai.log --quiet-idle run
```

## Log Filtering (Last N Minutes)

```
awk -F'\t' -v since="$(date -d '10 minutes ago' '+%Y-%m-%d %H:%M:%S')" 'substr($1,1,19) >= since' logs/paperless-ai.log
```

## Log Filtering (grep)

```
grep "Updated document" logs/paperless-ai.log
```

## Lock/Process Checks

Check the lock file:

```
cat /data/paperless-ai/app/logs/paperless-ai.lock
```

List running processes:

```
ps aux | grep paperless_ai_processor | grep -v grep
```

Kill all running instances:

```
pkill -f paperless_ai_processor.cli
```

## Llama.cpp Resource Usage

```
docker stats llm-llama-cpp-1
```

## Local llama.cpp (Docker)

Example docker-compose service for llama.cpp server:

```
make llama-up
```

To deploy the updated compose file on the server:

```
sudo cp /data/paperless-ai/app/docker-compose.llama-cpp.yml /data/llm/
docker compose -f /data/llm/docker-compose.llama-cpp.yml up -d --force-recreate
```

Ensure the model file name in `docker-compose.llama-cpp.yml` matches the GGUF you downloaded.
The default expects `/data/llm/models/meta-llama-3.1-8b-instruct-q4_k_m.gguf`.
The compose file disables the prompt cache (`--cache-ram 0`) to avoid RAM growth.
It also sets a memory limit of 6g for the llama.cpp container.

## Deploy (rsync)

```
make deploy SERVER=user@host SERVER_PATH=/path/to/app SSH_OPTS="-p 22 -i ~/.ssh/id_ed25519"
```

Configure the local provider in `config.toml`:

```
[providers.local]
endpoint = "http://localhost:8080"
mode = "chat"
api_path = "/v1/chat/completions"
health_path = "/health"
model = "llama3:8b"
temperature = 0.2
top_p = 0.9
timeout = 60
docker_compose_file = "/data/llm/docker-compose.llama-cpp.yml"
docker_service = "llama-cpp"
idle_shutdown_minutes = 15
startup_wait_seconds = 60
lifecycle_state_file = "logs/llama-idle.json"
```

If `idle_shutdown_minutes` is set and `docker_compose_file`/`docker_service` are provided,
the script will start llama.cpp on demand and stop it after the last activity has been idle
for that many minutes.
The cron user must be allowed to run `docker compose` for this to work.

## Troubleshooting (macOS SSL)

If you see `CERTIFICATE_VERIFY_FAILED` on macOS with the python.org installer, run:

```
/Applications/Python\ 3.10/Install\ Certificates.command
```

If that fails with permission errors, run it inside the project venv or install `certifi` in your venv:

```
source .venv/bin/activate
python -m pip install --upgrade certifi
```

You can also set a custom CA bundle or disable verification in `config.toml`:

```
[paperless]
ssl_verify = true
ca_bundle = "/path/to/ca-bundle.pem"
```

## Troubleshooting (Tag Visibility)

If `/api/tags/` returns an empty list but you see tags in your personal UI, the tag
objects likely have per-user permissions. Make sure the technical user (or its group)
is listed in each tag's "View" permissions. Once the user can see tags in the UI,
the API will return them and `ai-task/*` tags will be detected.

## Notes

- This first version uses Paperless-ngx's document `content` field.
- Provider modules are stubs with a clear interface so you can drop in real calls.

## Structure

- `paperless_ai_processor/runner.py`: orchestrates scanning + routing
- `paperless_ai_processor/tagging.py`: tag parsing and conventions
- `paperless_ai_processor/paperless.py`: minimal Paperless-ngx API client
- `paperless_ai_processor/providers/`: provider implementations
