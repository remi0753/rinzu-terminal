# Fall back to a sibling Rinzu checkout for local compiler development.
ifeq ($(shell command -v rinzu),)
export PATH := $(PATH):$(CURDIR)/../../rinzu/target/release:$(CURDIR)/../../rinzu/target/debug
endif

client := packages/cell-ui/librzui.1.dylib
commands := build/commands
scratch := build/rzui-tmp
export RINZU_CACHE_DIR ?= $(CURDIR)/$(scratch)/cache

.PHONY: run local tools clean
# Use env for the JIT command because macOS Make 3.81 otherwise searches
# its original PATH instead of the one exported to the recipe.
run: tools
	TMPDIR="$(CURDIR)/$(scratch)" /usr/bin/env sh scripts/run-terminal.sh

local: export RINZU_MACOS_SDK ?= ../../rinzuModules/rinzu-macos
local: run

tools: $(commands)/.built

$(scratch):
	mkdir -p "$@"

$(client): scripts/build-cell-ui.sh packages/cell-ui/native/rzui.c \
           packages/cell-ui/include/rzui.h packages/pty/native/cell_ui_socket.c \
           packages/pty/native/cell_ui_socket.h packages/pty/native/discovery.c | $(scratch)
	TMPDIR="$(CURDIR)/$(scratch)" ./scripts/build-cell-ui.sh

# One build produces both executables and their runtime directories. Track
# source directories too so deleting an input invalidates the build.
inputs := $(shell find commands/rzui packages/rzui packages/rzui-* packages/cell-ui \
            -name .rinzu -prune -o -name build -prune -o -name rinzu.lock -prune -o -print)
outputs := $(addprefix $(commands)/,rzui rzui-vm rzui.resources rzui-vm.resources \
             rzui.source-packages rzui-vm.source-packages vm.sb spec skills)
# Runtime files include compiler-generated names. An empty or incomplete
# inventory also forces a rebuild when upgrading from the old stamp file.
installed := $(shell cat $(commands)/.built 2>/dev/null)
ifeq ($(installed),)
.PHONY: $(commands)/.built
else ifneq ($(filter-out $(wildcard $(installed)),$(installed)),)
.PHONY: $(commands)/.built
endif

$(commands)/.built: Makefile scripts/build-rzui-vm.sh $(client) $(inputs) | $(scratch)
	$(RM) "$@"
	TMPDIR="$(CURDIR)/$(scratch)" ./scripts/build-rzui-vm.sh "$(commands)" "$(client)"
	find $(client) $(outputs) -print >"$@.tmp"
	mv "$@.tmp" "$@"

clean:
	$(RM) "$(client)"
	$(RM) -r "$(commands)" "$(scratch)"
