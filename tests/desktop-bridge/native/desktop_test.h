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
int64_t rinzu_terminal_test_unscaled_surfaces(void);
int64_t rinzu_terminal_test_window_opacity(_Bool translucent);
int64_t rinzu_terminal_test_environment(int64_t reason);
int64_t rinzu_terminal_test_input_source(int64_t mode);
int64_t rinzu_terminal_test_watch_marked_key(int64_t code);
int64_t rinzu_terminal_test_input_text(int64_t kind, const uint8_t *text,
                                       size_t length, int64_t location,
                                       int64_t selected_length,
                                       int64_t replacement,
                                       int64_t replacement_length);
int64_t rinzu_terminal_test_input_capture(int64_t index);
int64_t rinzu_terminal_test_input_queue(void);
int64_t rinzu_terminal_test_accessibility(int64_t mode);

int64_t rinzu_terminal_test_interaction(int64_t mode);
int64_t rinzu_terminal_test_transfer_focus(int64_t pid);
int64_t rinzu_terminal_test_quit_proposal(void);
int64_t rinzu_terminal_test_keyboard(int64_t kind, int64_t code,
                                     int64_t modifiers, const uint8_t *text,
                                     size_t length, const uint8_t *unmodified,
                                     size_t base_length, int64_t repeat);
int64_t rinzu_terminal_test_panel_pointer(int64_t kind, double x, double y,
                                          int64_t uptime_ns);
int64_t rinzu_terminal_test_pointer(int64_t kind, double x, double y,
                                    int64_t button, int64_t modifiers,
                                    double dx, double dy, int64_t phase,
                                    int64_t momentum, int64_t precise);

int64_t rinzu_terminal_test_workspace(int64_t operation, int64_t value,
                                      int64_t modifiers, const uint8_t *bytes,
                                      size_t length);

struct RzCellPresentation {
  int64_t drawables, presented, dropped, pending, width, height, displayHz;
};

struct RzCellDrawable {
  int64_t begin, acquired, shown;
};

int64_t rinzu_terminal_test_cell_presentation_start(void);
int64_t rinzu_terminal_test_cell_presentation_reset(void);
int64_t rinzu_terminal_test_cell_presentation_stop(void);
void rinzu_terminal_test_cell_presentation(struct RzCellPresentation *output);
double rinzu_terminal_test_cell_presentation_time(int64_t index);
void rinzu_terminal_test_cell_drawable(int64_t index,
                                       struct RzCellDrawable *output);
#endif
