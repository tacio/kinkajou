ULTRA := .toolchain/ultra
SRC := $(wildcard lib/floe/*.ultra cli/*.ultra)

floe: $(ULTRA) $(SRC)
	@rm -f $@.new
	$(ULTRA) build cli/main.ultra --lib-dir lib -o $@.new
	@mv -f $@.new $@

$(ULTRA): toolchain/build.sh $(wildcard toolchain/*.patch)
	toolchain/build.sh
	@touch $@

.PHONY: test fuzz formats bench clean
test: floe
	$(ULTRA) test tests/num_test.ultra
	$(ULTRA) test tests/floe_test.ultra
	$(ULTRA) test tests/formats_test.ultra
	$(ULTRA) check models/pool.ultra
	tests/fuzz.py ./floe --cases 300

# Against Arrow, Polars, DuckDB and GEOS, which uv fetches on the first run.
formats: floe
	@command -v uv >/dev/null || { echo "make formats needs uv (https://docs.astral.sh/uv/)"; exit 1; }
	tests/format_fuzz.py ./floe
	tests/geo_fuzz.py ./floe

fuzz: floe
	tests/fuzz.py ./floe --cases 20000

bench: floe
	bench/run.py ./floe

clean:
	rm -f floe floe.new
