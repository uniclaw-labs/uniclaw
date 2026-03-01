# Alexa Extension (Planned)

This extension will provide an Amazon Alexa Skill to control your vehicle
via voice commands like "Alexa, ask UniClaw for my battery level."

## Architecture

- Python Lambda function (or FastAPI service) behind Alexa Skills Kit
- Receives Alexa intents, maps them to Vehicle API calls
- Returns speech responses

## Implementation Notes

- Use `ask-sdk` (Alexa Skills Kit SDK for Python)
- Intents: GetStatus, LockVehicle, UnlockVehicle, StartClimate, StopClimate, etc.
- Runs as a Docker service alongside vehicle-service
- Requires Alexa Developer Console setup for skill registration

## Status

Not yet implemented. Contributions welcome.
