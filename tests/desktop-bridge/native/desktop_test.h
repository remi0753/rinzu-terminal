#ifndef RINZU_TERMINAL_DESKTOP_TEST_H
#define RINZU_TERMINAL_DESKTOP_TEST_H

#include <stddef.h>
#include <stdint.h>

int64_t rinzu_terminal_test_key(int64_t code, int64_t modifiers,
                                const uint8_t *text, size_t length,
                                int64_t repeat);
int64_t rinzu_terminal_test_focused(void);
int64_t rinzu_terminal_test_close(int64_t quit);
int64_t rinzu_terminal_test_describe_surface(void);
int64_t rinzu_terminal_test_environment(int64_t reason);
int64_t rinzu_terminal_test_input_source(int64_t mode);
int64_t rinzu_terminal_test_input_text(int64_t kind, const uint8_t *text,
                                       size_t length, int64_t location,
                                       int64_t selected_length,
                                       int64_t replacement,
                                       int64_t replacement_length);
int64_t rinzu_terminal_test_input_capture(int64_t index);
int64_t rinzu_terminal_test_input_queue(void);
int64_t rinzu_terminal_test_accessibility(int64_t mode);

#endif
