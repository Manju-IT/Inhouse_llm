"""Version 1 of the PersonalOS AI HTTP API.

Routers in this package are mounted under ``/api/v1`` by the application
factory. Any breaking change to a route contract requires a new versioned
package rather than modifying v1 in place.
"""