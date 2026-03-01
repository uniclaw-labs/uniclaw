# Google Home Extension (Planned)

This extension will provide a Google Home Action to control your vehicle
via Google Assistant commands.

## Architecture

- Python service implementing Google Actions fulfillment webhook
- Receives action intents, maps them to Vehicle API calls
- Returns structured responses for Google Assistant

## Implementation Notes

- Use Actions on Google / Dialogflow for intent matching
- Device traits: OnOff (climate), LockUnlock (doors), EnergyStorage (battery)
- Runs as a Docker service alongside vehicle-service
- Requires Google Actions Console setup

## Status

Not yet implemented. Contributions welcome.
