.PHONY: test build

test:
	cd python && python3 -m unittest
	cd js && npm ci && npm test

build:
	cd python && python3 -m build  # needs: pip install build
	cd js && npm pack --dry-run
