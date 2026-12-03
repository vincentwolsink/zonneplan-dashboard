"""Container entrypoint: no arguments runs the web server, otherwise the dashboard CLI (login, otp, build)."""
import sys

if len(sys.argv) > 1:
    import dashboard
    dashboard.main(sys.argv[1:])
else:
    import server
    server.main()
