"""Small real ncurses application for the owned PTY acceptance runner."""

import curses
import locale


def run(screen):
    curses.noecho()
    curses.cbreak()
    screen.keypad(True)
    marker = "RINZU_NCURSES_READY"
    while True:
        screen.erase()
        screen.border()
        rows, columns = screen.getmaxyx()
        screen.addstr(1, 2, marker)
        screen.addstr(2, 2, f"RINZU_NCURSES_SIZE:{rows}x{columns}")
        screen.addstr(3, 2, "A日😀B")
        screen.refresh()
        key = screen.getch()
        if key == ord("q"):
            break
        if key == curses.KEY_UP:
            marker = "RINZU_NCURSES_KEY_UP"
        elif key == curses.KEY_RESIZE:
            marker = "RINZU_NCURSES_RESIZE"
        else:
            marker = f"RINZU_NCURSES_INPUT:{key}"


if __name__ == "__main__":
    locale.setlocale(locale.LC_ALL, "")
    curses.wrapper(run)
    print("RINZU_NCURSES_DONE")
