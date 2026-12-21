PYTHON ?= python3
export PYTHONPATH := src

.PHONY: help test demo gate report benchmark assets compile api docker clean

help:
	@echo "make test       - run the offline unittest suite"
	@echo "make demo       - seed synthetic data, eval baseline vs regressed, gate"
	@echo "make gate       - regression gate demo (regressed scenario, exits 1)"
	@echo "make report     - print a Markdown eval report"
	@echo "make benchmark  - local ingest/eval/analytics timings (this machine)"
	@echo "make assets     - regenerate assets/*.svg mockups"
	@echo "make compile    - byte-compile every Python file"
	@echo "make api        - run the optional FastAPI server (needs requirements.txt)"
	@echo "make docker     - build the Docker image"

test:
	$(PYTHON) -m unittest discover -s tests -v

demo:
	$(PYTHON) -m eval_observatory demo

gate:
	$(PYTHON) -m eval_observatory gate --scenario regressed

report:
	$(PYTHON) -m eval_observatory report --format markdown

benchmark:
	$(PYTHON) scripts/benchmark.py

assets:
	$(PYTHON) scripts/generate_assets.py

compile:
	$(PYTHON) -m compileall -q src app examples scripts tests

api:
	uvicorn app.main:app --reload

docker:
	docker build -t agent-eval-observatory .

clean:
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	rm -f *.db report.md report.json
