.PHONY: venv install run run-debug certs llama-up llama-down deploy

VENV ?= .venv
PYTHON := $(VENV)/bin/python

venv:
	python3 -m venv $(VENV)

install: venv
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -r requirements.txt

certs:
	@if [ "$$(uname -s)" = "Darwin" ]; then \
		echo "Installing certifi into the venv for macOS SSL support"; \
		$(PYTHON) -m pip install --upgrade certifi; \
	else \
		echo "certs target is only needed on macOS (Darwin)"; \
	fi

run:
	$(PYTHON) -m paperless_ai_processor.cli --config config.toml run

run-debug:
	$(PYTHON) -m paperless_ai_processor.cli --config config.toml --log-level DEBUG run

llama-up:
	docker compose -f docker-compose.llama-cpp.yml up

llama-down:
	docker compose -f docker-compose.llama-cpp.yml down

deploy:
	@if [ -z "$(SERVER)" ] || [ -z "$(SERVER_PATH)" ]; then \
		echo "Usage: make deploy SERVER=user@host SERVER_PATH=/path/to/app"; \
		exit 1; \
	fi
	rsync -av --delete --exclude .venv --exclude .git --exclude logs -e "ssh $(SSH_OPTS)" ./ $(SERVER):$(SERVER_PATH)/
