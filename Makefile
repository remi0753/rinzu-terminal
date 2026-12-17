# Also support the sibling Rinzu checkout described in examples/cell-ui.
ifeq ($(shell command -v rinzu),)
export PATH := $(PATH):$(CURDIR)/../../rinzu/target/release:$(CURDIR)/../../rinzu/target/debug
endif

client := packages/cell-ui/librzui.1.dylib
commands := build/commands
scratch := build/rzui-tmp
export RINZU_CACHE_DIR ?= $(CURDIR)/$(scratch)/cache

.PHONY: run tools clean
# Use env for the JIT command because macOS Make 3.81 otherwise searches
# its original PATH instead of the one exported to the recipe.
run: tools
	TMPDIR="$(CURDIR)/$(scratch)" rinzu modules sync
	/usr/bin/env rinzu run .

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
outputs := $(client) $(addprefix $(commands)/,rzui rzui-vm rzui.resources rzui-vm.resources \
             rzui.source-packages rzui-vm.source-packages vm.sb spec skills)
ifneq ($(filter-out $(wildcard $(outputs)),$(outputs)),)
.PHONY: $(commands)/.built
endif

$(commands)/.built: Makefile scripts/build-rzui-vm.sh $(client) $(inputs) | $(scratch)
	$(RM) "$@"
	TMPDIR="$(CURDIR)/$(scratch)" ./scripts/build-rzui-vm.sh "$(commands)" "$(client)"
	touch "$@"

clean:
	$(RM) "$(client)"
	$(RM) -r "$(commands)" "$(scratch)"
