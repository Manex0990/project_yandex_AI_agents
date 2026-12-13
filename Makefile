.PHONY: install run check test gate

install:
	pip install -r requirements.txt

run:
	flask --app app run --debug

check:
	ruff check app tests scripts

test:
	pytest -q

gate:
	bash scripts/review_gate.sh
