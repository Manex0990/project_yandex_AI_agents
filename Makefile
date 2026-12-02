.PHONY: install run check test

install:
	pip install -r requirements.txt

run:
	flask --app app run --debug

check:
	ruff check app tests

test:
	pytest -q
