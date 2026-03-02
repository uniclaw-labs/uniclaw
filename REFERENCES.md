# References & Acknowledgments

UniClaw builds on the work of many open-source projects and contributors. This file provides proper attribution to everyone whose work made this possible.

## Core Framework

| Project | Description | License |
|---------|-------------|---------|
| [ZeroClaw](https://github.com/zeroclaw-labs/zeroclaw) | AI agent framework powering the natural language interface, with native WhatsApp Web and Telegram channels (Rust) | — |
| [FastAPI](https://github.com/tiangolo/fastapi) | High-performance Python web framework for the Vehicle API | MIT |
| [Anthropic Claude](https://www.anthropic.com/) | LLM powering natural language understanding and tool use | — |

## Vehicle Provider Libraries

These open-source Python libraries are used directly as dependencies for library-backed providers.

| Library | Provider | Author(s) | GitHub |
|---------|----------|-----------|--------|
| [bimmer-connected](https://pypi.org/project/bimmer-connected/) | BMW / Mini | bimmer-connected contributors | [bimmer-connected/bimmer_connected](https://github.com/bimmer-connected/bimmer_connected) |
| [tesla-fleet-api](https://pypi.org/project/tesla-fleet-api/) | Tesla | Teslemetry | [Teslemetry/python-tesla-fleet-api](https://github.com/Teslemetry/python-tesla-fleet-api) |
| [hyundai-kia-connect-api](https://pypi.org/project/hyundai-kia-connect-api/) | Hyundai / Kia / Genesis | Hyundai-Kia-Connect contributors | [Hyundai-Kia-Connect/hyundai_kia_connect_api](https://github.com/Hyundai-Kia-Connect/hyundai_kia_connect_api) |
| [renault-api](https://pypi.org/project/renault-api/) | Renault | hacf-fr contributors | [hacf-fr/renault-api](https://github.com/hacf-fr/renault-api) |
| [subarulink](https://pypi.org/project/subarulink/) | Subaru | G-Two | [G-Two/subarulink](https://github.com/G-Two/subarulink) |
| [weconnect](https://pypi.org/project/weconnect/) | Volkswagen | Till Steinbach | [tillsteinbach/WeConnect](https://github.com/tillsteinbach/WeConnect) |
| [pymazda](https://pypi.org/project/pymazda/) | Mazda | greatwhiteshark | [greatwhiteshark/pymazda](https://github.com/greatwhiteshark/pymazda) |
| [pyporscheconnectapi](https://pypi.org/project/pyporscheconnectapi/) | Porsche | farfar | [farfar/pyporscheconnectapi](https://github.com/farfar/pyporscheconnectapi) |
| [skodaconnect](https://pypi.org/project/skodaconnect/) | Skoda | lukacin | [lukacin/skodaconnect](https://github.com/lukacin/skodaconnect) |
| [jlrpy](https://pypi.org/project/jlrpy/) | Jaguar / Land Rover | jaguarlandroverpy | [jaguarlandroverpy/jaguarlandroverpy](https://github.com/jaguarlandroverpy/jaguarlandroverpy) |
| [audiconnectpy](https://pypi.org/project/audiconnectpy/) | Audi | cjne | [cjne/audiconnectpy](https://github.com/cjne/audiconnectpy) |

## Home Assistant Integrations

The following Home Assistant integrations served as the reference implementations for our custom API client providers. API endpoints, authentication flows, and command structures were ported from these projects.

### Custom HA Integrations

| Integration | Provider | Author | GitHub |
|-------------|----------|--------|--------|
| ha_kia_hyundai_USA | Kia Connect (USA) | [MarcusTaz](https://github.com/MarcusTaz) | [MarcusTaz/ha_kia_hyundai_USA](https://github.com/MarcusTaz/ha_kia_hyundai_USA) |
| fordpass-ha | Ford (FordPass) | [itchannel](https://github.com/itchannel) | [itchannel/fordpass-ha](https://github.com/itchannel/fordpass-ha) |
| ha-onstar | Chevrolet / GM (OnStar) | [WrathOfChris](https://github.com/WrathOfChris) | [WrathOfChris/ha-onstar](https://github.com/WrathOfChris/ha-onstar) |
| hass-stellantis | Stellantis (Citroen/Peugeot/Fiat/Jeep) | [Cyr-ius](https://github.com/Cyr-ius) | [Cyr-ius/hass-stellantis](https://github.com/Cyr-ius/hass-stellantis) |
| ha-cupra | CUPRA | [daernsinstansen](https://github.com/daernsinstansen) | [daernsinstansen/ha-cupra](https://github.com/daernsinstansen/ha-cupra) |
| ha-hondaconnect | Honda | [nzapponi](https://github.com/nzapponi) | [nzapponi/ha-hondaconnect](https://github.com/nzapponi/ha-hondaconnect) |
| ha-lucidmotors | Lucid Motors | [borski](https://github.com/borski) | [borski/ha-lucidmotors](https://github.com/borski/ha-lucidmotors) |
| nio_connect | NIO | [lipeng765](https://github.com/lipeng765) | [lipeng765/nio_connect](https://github.com/lipeng765/nio_connect) |
| home-assistant-rivian | Rivian | [bretterer](https://github.com/bretterer) | [bretterer/home-assistant-rivian](https://github.com/bretterer/home-assistant-rivian) |
| homeassistant-custom-components-seat | SEAT | [farfar](https://github.com/farfar) | [farfar/homeassistant-custom-components-seat](https://github.com/farfar/homeassistant-custom-components-seat) |
| byd_vehicles | BYD | [futuramd](https://github.com/futuramd) | [futuramd/byd_vehicles](https://github.com/futuramd/byd_vehicles) |
| xpeng | XPeng | [nicois](https://github.com/nicois) | [nicois/xpeng](https://github.com/nicois/xpeng) |
| ha-volvo-cars | Volvo (AAOS) | [thomasddn](https://github.com/thomasddn) | [thomasddn/ha-volvo-cars](https://github.com/thomasddn/ha-volvo-cars) |

### HA Core Integrations

These providers were ported from integrations included in Home Assistant core.

| Integration | Provider | Source |
|-------------|----------|--------|
| nissan_leaf | Nissan Leaf | [HA core](https://github.com/home-assistant/core/tree/dev/homeassistant/components/nissan_leaf) |
| polestar | Polestar | [HA core](https://github.com/home-assistant/core/tree/dev/homeassistant/components/polestar) |
| toyota | Toyota | [HA core](https://github.com/home-assistant/core/tree/dev/homeassistant/components/toyota) |
| mercedes_me | Mercedes-Benz | [HA core](https://github.com/home-assistant/core/tree/dev/homeassistant/components/mercedes_me) |

## Voice Assistant SDKs

| Library | Used For | GitHub |
|---------|----------|--------|
| [ask-sdk-core](https://pypi.org/project/ask-sdk-core/) | Alexa skill request handling and response building | [alexa/alexa-skills-kit-sdk-for-python](https://github.com/alexa/alexa-skills-kit-sdk-for-python) |
| [ask-sdk-webservice-support](https://pypi.org/project/ask-sdk-webservice-support/) | Alexa request signature verification | [alexa/alexa-skills-kit-sdk-for-python](https://github.com/alexa/alexa-skills-kit-sdk-for-python) |

## Other Dependencies

| Library | Purpose |
|---------|---------|
| [aiohttp](https://github.com/aio-libs/aiohttp) | Async HTTP client for all custom API clients |
| [pydantic-settings](https://github.com/pydantic/pydantic-settings) | Environment-based configuration management |
| [slowapi](https://github.com/laurentS/slowapi) | Rate limiting for FastAPI endpoints |
| [cryptography](https://github.com/pyca/cryptography) | Fernet encryption for secrets at rest |
| [uvicorn](https://github.com/encode/uvicorn) | ASGI server |
| [certifi](https://github.com/certifi/python-certifi) | TLS certificate bundle |

## Thank You

Special thanks to the Home Assistant community and all the individual developers who reverse-engineered vehicle APIs and built open-source integrations. Without their work, supporting 27+ vehicle brands would not have been possible.
