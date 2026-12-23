# AnimeDL compatibility entry point.
# The unified entry point lives in main.py.  main.main() is synchronous and
# owns the event loop; do not pass its return value to run_until_complete().
import main


if __name__ == "__main__":
    main.main()
