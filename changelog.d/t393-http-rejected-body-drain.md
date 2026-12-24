### Fixed

- A rejected write no longer resets the connection before the caller reads the `403`: a pre-body scope, method, or admission rejection drains the length-validated body under a 1 s bound, so Windows clients see the response instead of `WinError 10053`. The connection still closes, so an unread body cannot desynchronize a keep-alive request.
