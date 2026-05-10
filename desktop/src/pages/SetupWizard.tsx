import { useState, useEffect, useRef, useCallback, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { load } from "@tauri-apps/plugin-store";
import { useQueryClient } from "@tanstack/react-query";
import {
  Car,
  Check,
  ChevronRight,
  ChevronLeft,
  Folder,
  Loader2,
  MessageSquare,
  Key,
  Rocket,
  Shield,
  Cpu,
  Terminal,
  Sparkles,
} from "lucide-react";
import { useDockerCheck, useDockerStart } from "../hooks/useDocker";
import { useAuthStore } from "../stores/authStore";
import { fetchProviderModels, type AiModel } from "../api/docker";
import {
  fetchProviderAuthStatus,
  triggerProviderLogin,
  submitProviderOtp,
  authenticateTeslaPersonal,
  registerTeslaFleetApp,
  getTeslaFleetOAuthUrl,
  submitTeslaFleetCallback,
} from "../api/providers";
import { ApiError } from "../api/client";
import { authenticateTeslaPersonalAutomated } from "../utils/teslaOAuth";

// ═══════════════════════════════════════════════════════════════════
// Provider & Channel definitions (mirroring setup.sh)
// ═══════════════════════════════════════════════════════════════════

interface FieldDef {
  key: string;
  label: string;
  type: "text" | "password" | "select";
  options?: string[];
  default?: string;
  hint?: string;
}

interface ProviderDef {
  name: string;
  slug: string;
  fields: FieldDef[];
}

interface ChannelDef {
  name: string;
  slug: string;
  fields: FieldDef[];
}

const PROVIDER_GROUPS: { label: string; providers: ProviderDef[] }[] = [
  {
    label: "Asian brands",
    providers: [
      {
        name: "Kia Connect",
        slug: "kia",
        fields: [
          { key: "KIA_USERNAME", label: "Email", type: "text" },
          { key: "KIA_PASSWORD", label: "Password", type: "password" },
          {
            key: "KIA_OTP_NOTIFY_TYPE",
            label: "OTP delivery",
            type: "select",
            options: ["EMAIL", "SMS"],
            default: "EMAIL",
          },
        ],
      },
      {
        name: "Hyundai / Genesis",
        slug: "hyundai_kia",
        fields: [
          { key: "HYUNDAI_KIA_USERNAME", label: "Email", type: "text" },
          { key: "HYUNDAI_KIA_PASSWORD", label: "Password", type: "password" },
          {
            key: "HYUNDAI_KIA_BRAND",
            label: "Brand",
            type: "select",
            options: ["1", "2", "3"],
            default: "2",
            hint: "1=Kia, 2=Hyundai, 3=Genesis",
          },
          {
            key: "HYUNDAI_KIA_REGION",
            label: "Region",
            type: "select",
            options: ["1", "2", "3", "4", "5"],
            default: "3",
            hint: "1=Europe, 2=Canada, 3=USA, 4=China, 5=Australia",
          },
          { key: "HYUNDAI_KIA_PIN", label: "PIN (for remote commands)", type: "password" },
        ],
      },
      {
        name: "Toyota",
        slug: "toyota",
        fields: [
          { key: "TOYOTA_USERNAME", label: "Email", type: "text" },
          { key: "TOYOTA_PASSWORD", label: "Password", type: "password" },
          {
            key: "TOYOTA_REGION",
            label: "Region",
            type: "select",
            options: ["NA", "EU", "JP"],
            default: "NA",
          },
        ],
      },
      {
        name: "Honda",
        slug: "honda",
        fields: [
          { key: "HONDA_USERNAME", label: "Email", type: "text" },
          { key: "HONDA_PASSWORD", label: "Password", type: "password" },
          {
            key: "HONDA_REGION",
            label: "Region",
            type: "select",
            options: ["NA", "EU"],
            default: "NA",
          },
        ],
      },
      {
        name: "Acura",
        slug: "acura",
        fields: [
          { key: "ACURA_USERNAME", label: "Email", type: "text" },
          { key: "ACURA_PASSWORD", label: "Password", type: "password" },
        ],
      },
      {
        name: "Nissan",
        slug: "nissan",
        fields: [
          { key: "NISSAN_USERNAME", label: "Email", type: "text" },
          { key: "NISSAN_PASSWORD", label: "Password", type: "password" },
          {
            key: "NISSAN_REGION",
            label: "Region",
            type: "select",
            options: ["US", "EU", "JP", "AU"],
            default: "US",
          },
        ],
      },
      {
        name: "Mazda",
        slug: "mazda",
        fields: [
          { key: "MAZDA_EMAIL", label: "Email", type: "text" },
          { key: "MAZDA_PASSWORD", label: "Password", type: "password" },
          {
            key: "MAZDA_REGION",
            label: "Region",
            type: "select",
            options: ["MNAO", "MME", "MJO"],
            default: "MNAO",
            hint: "MNAO=North America, MME=Europe, MJO=Japan",
          },
        ],
      },
      {
        name: "Subaru",
        slug: "subaru",
        fields: [
          { key: "SUBARU_USERNAME", label: "Email", type: "text" },
          { key: "SUBARU_PASSWORD", label: "Password", type: "password" },
          { key: "SUBARU_PIN", label: "PIN (for remote commands)", type: "password" },
          { key: "SUBARU_DEVICE_NAME", label: "Device name", type: "text", default: "UniClaw" },
        ],
      },
    ],
  },
  {
    label: "European brands",
    providers: [
      {
        name: "BMW / Mini",
        slug: "bmw",
        fields: [
          { key: "BMW_USERNAME", label: "Email", type: "text" },
          { key: "BMW_PASSWORD", label: "Password", type: "password" },
          {
            key: "BMW_REGION",
            label: "Region",
            type: "select",
            options: ["NORTH_AMERICA", "REST_OF_WORLD", "CHINA"],
            default: "NORTH_AMERICA",
          },
        ],
      },
      {
        name: "Mercedes-Benz",
        slug: "mercedes",
        fields: [
          {
            key: "MERCEDES_CLIENT_ID",
            label: "Client ID",
            type: "text",
            hint: "From developer.mercedes-benz.com",
          },
          { key: "MERCEDES_CLIENT_SECRET", label: "Client secret", type: "password" },
          { key: "MERCEDES_ACCESS_TOKEN", label: "Access token", type: "password" },
          { key: "MERCEDES_REFRESH_TOKEN", label: "Refresh token (optional)", type: "password" },
        ],
      },
      {
        name: "Audi",
        slug: "audi",
        fields: [
          { key: "AUDI_USERNAME", label: "Email", type: "text" },
          { key: "AUDI_PASSWORD", label: "Password", type: "password" },
          { key: "AUDI_COUNTRY", label: "Country code", type: "text", default: "US" },
          { key: "AUDI_SPIN", label: "S-PIN (for remote commands)", type: "password" },
        ],
      },
      {
        name: "Volkswagen",
        slug: "volkswagen",
        fields: [
          { key: "VOLKSWAGEN_USERNAME", label: "Email", type: "text" },
          { key: "VOLKSWAGEN_PASSWORD", label: "Password", type: "password" },
        ],
      },
      {
        name: "Porsche",
        slug: "porsche",
        fields: [
          { key: "PORSCHE_USERNAME", label: "Email", type: "text" },
          { key: "PORSCHE_PASSWORD", label: "Password", type: "password" },
        ],
      },
      {
        name: "Volvo",
        slug: "volvo",
        fields: [
          { key: "VOLVO_USERNAME", label: "Email", type: "text" },
          { key: "VOLVO_PASSWORD", label: "Password", type: "password" },
          {
            key: "VOLVO_VCC_API_KEY",
            label: "VCC API key (optional)",
            type: "text",
            hint: "From developer.volvocars.com",
          },
        ],
      },
      {
        name: "Renault",
        slug: "renault",
        fields: [
          { key: "RENAULT_USERNAME", label: "Email", type: "text" },
          { key: "RENAULT_PASSWORD", label: "Password", type: "password" },
          { key: "RENAULT_LOCALE", label: "Locale", type: "text", default: "en_US" },
          { key: "RENAULT_ACCOUNT_ID", label: "Account ID (optional)", type: "text" },
        ],
      },
      {
        name: "Polestar",
        slug: "polestar",
        fields: [
          { key: "POLESTAR_USERNAME", label: "Email", type: "text" },
          { key: "POLESTAR_PASSWORD", label: "Password", type: "password" },
        ],
      },
      {
        name: "Skoda",
        slug: "skoda",
        fields: [
          { key: "SKODA_USERNAME", label: "Email", type: "text" },
          { key: "SKODA_PASSWORD", label: "Password", type: "password" },
        ],
      },
      {
        name: "SEAT",
        slug: "seat",
        fields: [
          { key: "SEAT_USERNAME", label: "Email", type: "text" },
          { key: "SEAT_PASSWORD", label: "Password", type: "password" },
        ],
      },
      {
        name: "CUPRA",
        slug: "cupra",
        fields: [
          { key: "CUPRA_USERNAME", label: "Email", type: "text" },
          { key: "CUPRA_PASSWORD", label: "Password", type: "password" },
        ],
      },
      {
        name: "Stellantis",
        slug: "stellantis",
        fields: [
          { key: "STELLANTIS_USERNAME", label: "Email", type: "text" },
          { key: "STELLANTIS_PASSWORD", label: "Password", type: "password" },
          {
            key: "STELLANTIS_BRAND",
            label: "Brand",
            type: "select",
            options: [
              "citroen",
              "peugeot",
              "ds",
              "opel",
              "vauxhall",
              "fiat",
              "jeep",
              "alfaromeo",
            ],
            default: "peugeot",
            hint: "Citroen, Peugeot, DS, Opel, Vauxhall, Fiat, Jeep, Alfa Romeo",
          },
          { key: "STELLANTIS_CLIENT_ID", label: "Client ID", type: "text" },
          { key: "STELLANTIS_CLIENT_SECRET", label: "Client secret", type: "password" },
        ],
      },
    ],
  },
  {
    label: "American brands",
    providers: [
      {
        name: "Tesla (Fleet API)",
        slug: "tesla_fleet",
        fields: [
          {
            key: "TESLA_CLIENT_ID",
            label: "Client ID",
            type: "text",
            hint: "From developer.tesla.com → Your App → Client ID",
          },
          {
            key: "TESLA_CLIENT_SECRET",
            label: "Client secret",
            type: "password",
            hint: "From developer.tesla.com → Your App → Client secret",
          },
          {
            key: "TESLA_FLEET_REGION",
            label: "Region",
            type: "select",
            options: ["NA", "EU", "CN"],
            default: "NA",
            hint: "NA = North America, EU = Europe, CN = China",
          },
          {
            key: "TESLA_FLEET_DOMAIN",
            label: "Registered domain",
            type: "text",
            default: "",
            hint: "A real public domain registered as Allowed Origin on developer.tesla.com (e.g. myapp.example.com). Tesla does not accept localhost or localhost:port.",
          },
          {
            key: "TESLA_ACCESS_TOKEN",
            label: "Access token (optional — leave blank to register now)",
            type: "password",
            hint: "If you already have a user-level Fleet API token, paste it here. Otherwise leave blank and the wizard will register your app automatically.",
          },
        ],
      },
      {
        name: "Tesla (Personal Account)",
        slug: "tesla_personal",
        fields: [],
      },
      {
        name: "Ford",
        slug: "ford",
        fields: [
          { key: "FORD_USERNAME", label: "Email", type: "text" },
          { key: "FORD_PASSWORD", label: "Password", type: "password" },
          { key: "FORD_VIN", label: "VIN (optional)", type: "text" },
        ],
      },
      {
        name: "Chevrolet / GM (OnStar)",
        slug: "onstar",
        fields: [
          { key: "ONSTAR_USERNAME", label: "Email", type: "text" },
          { key: "ONSTAR_PASSWORD", label: "Password", type: "password" },
          { key: "ONSTAR_PIN", label: "PIN (for remote commands)", type: "password" },
          { key: "ONSTAR_VIN", label: "VIN (optional)", type: "text" },
        ],
      },
      {
        name: "Rivian",
        slug: "rivian",
        fields: [
          { key: "RIVIAN_USERNAME", label: "Email", type: "text" },
          { key: "RIVIAN_PASSWORD", label: "Password", type: "password" },
          {
            key: "RIVIAN_OTP_NOTIFY_TYPE",
            label: "OTP delivery",
            type: "select",
            options: ["EMAIL", "SMS"],
            default: "EMAIL",
          },
        ],
      },
      {
        name: "Lucid",
        slug: "lucid",
        fields: [
          { key: "LUCID_USERNAME", label: "Email", type: "text" },
          { key: "LUCID_PASSWORD", label: "Password", type: "password" },
        ],
      },
    ],
  },
  {
    label: "Chinese brands",
    providers: [
      {
        name: "BYD",
        slug: "byd",
        fields: [
          { key: "BYD_USERNAME", label: "Email", type: "text" },
          { key: "BYD_PASSWORD", label: "Password", type: "password" },
        ],
      },
      {
        name: "NIO",
        slug: "nio",
        fields: [
          { key: "NIO_USERNAME", label: "Email", type: "text" },
          { key: "NIO_PASSWORD", label: "Password", type: "password" },
        ],
      },
      {
        name: "XPeng",
        slug: "xpeng",
        fields: [
          { key: "XPENG_USERNAME", label: "Email", type: "text" },
          { key: "XPENG_PASSWORD", label: "Password", type: "password" },
        ],
      },
    ],
  },
  {
    label: "Other",
    providers: [
      {
        name: "Jaguar / Land Rover",
        slug: "jlr",
        fields: [
          { key: "JLR_USERNAME", label: "Email", type: "text" },
          { key: "JLR_PASSWORD", label: "Password", type: "password" },
        ],
      },
      {
        name: "Demo mode (fake vehicles)",
        slug: "demo",
        fields: [],
      },
    ],
  },
];

const CHANNEL_GROUPS: { label: string; channels: ChannelDef[] }[] = [
  {
    label: "Chat apps",
    channels: [
      {
        name: "WhatsApp Web",
        slug: "whatsapp",
        fields: [
          { key: "WHATSAPP_PHONE", label: "Phone number (digits, with country code)", type: "text" },
          { key: "WHATSAPP_ALLOWED", label: "Allowed contacts (comma-separated)", type: "text" },
        ],
      },
      {
        name: "Telegram",
        slug: "telegram",
        fields: [
          { key: "TELEGRAM_BOT_TOKEN", label: "Bot token (from @BotFather)", type: "password" },
          { key: "TELEGRAM_ALLOWED_USER", label: "User ID or @username", type: "text" },
        ],
      },
      {
        name: "Discord",
        slug: "discord",
        fields: [
          { key: "DISCORD_BOT_TOKEN", label: "Bot token", type: "password" },
          { key: "DISCORD_ALLOWED_USERS", label: "Allowed user IDs (comma-separated)", type: "text" },
        ],
      },
      {
        name: "Slack",
        slug: "slack",
        fields: [
          { key: "SLACK_BOT_TOKEN", label: "Bot token (xoxb-...)", type: "password" },
          { key: "SLACK_APP_TOKEN", label: "App token (xapp-...)", type: "password" },
          { key: "SLACK_ALLOWED_USERS", label: "Allowed user IDs (optional)", type: "text" },
        ],
      },
      {
        name: "Matrix",
        slug: "matrix",
        fields: [
          { key: "MATRIX_HOMESERVER", label: "Homeserver URL", type: "text", default: "https://matrix.org" },
          { key: "MATRIX_ACCESS_TOKEN", label: "Access token", type: "password" },
          { key: "MATRIX_ALLOWED_USERS", label: "Allowed users (@user:server)", type: "text" },
        ],
      },
      {
        name: "Mattermost",
        slug: "mattermost",
        fields: [
          { key: "MATTERMOST_URL", label: "Server URL", type: "text" },
          { key: "MATTERMOST_TOKEN", label: "Bot token", type: "password" },
          { key: "MATTERMOST_ALLOWED_USERS", label: "Allowed user IDs (optional)", type: "text" },
        ],
      },
      {
        name: "IRC",
        slug: "irc",
        fields: [
          { key: "IRC_SERVER", label: "Server", type: "text", default: "irc.libera.chat" },
          { key: "IRC_PORT", label: "Port", type: "text", default: "6697" },
          { key: "IRC_NICK", label: "Nick", type: "text", default: "uniclaw-bot" },
          { key: "IRC_CHANNELS", label: "Channels (comma-separated)", type: "text", default: "#uniclaw" },
          { key: "IRC_ALLOWED_USERS", label: "Allowed nicks (optional)", type: "text" },
        ],
      },
      {
        name: "Lark / Feishu",
        slug: "lark",
        fields: [
          { key: "LARK_APP_ID", label: "App ID", type: "text" },
          { key: "LARK_APP_SECRET", label: "App secret", type: "password" },
          { key: "LARK_ALLOWED_USERS", label: "Allowed user IDs (optional)", type: "text" },
        ],
      },
    ],
  },
  {
    label: "Other",
    channels: [
      {
        name: "Email (IMAP + SMTP)",
        slug: "email",
        fields: [
          { key: "EMAIL_IMAP_HOST", label: "IMAP host", type: "text", default: "imap.gmail.com" },
          { key: "EMAIL_SMTP_HOST", label: "SMTP host", type: "text", default: "smtp.gmail.com" },
          { key: "EMAIL_USERNAME", label: "Email address", type: "text" },
          { key: "EMAIL_PASSWORD", label: "Password (or app password)", type: "password" },
          { key: "EMAIL_ALLOWED_SENDERS", label: "Allowed senders (comma-separated)", type: "text" },
        ],
      },
      {
        name: "Webhook",
        slug: "webhook",
        fields: [
          { key: "WEBHOOK_PORT", label: "Webhook port", type: "text", default: "8080" },
          { key: "WEBHOOK_SECRET", label: "Webhook secret (HMAC)", type: "password" },
        ],
      },
      {
        name: "WhatsApp Business (Meta Cloud)",
        slug: "whatsapp_business",
        fields: [
          { key: "WHATSAPP_BUSINESS_TOKEN", label: "Permanent access token", type: "password" },
          { key: "WHATSAPP_BUSINESS_PHONE_ID", label: "Phone number ID", type: "text" },
          { key: "WHATSAPP_VERIFY_TOKEN", label: "Verify token", type: "text" },
        ],
      },
    ],
  },
];

// Flatten for lookup
const ALL_PROVIDERS = PROVIDER_GROUPS.flatMap((g) => g.providers);
const ALL_CHANNELS = CHANNEL_GROUPS.flatMap((g) => g.channels);

// Export for reuse in Providers page
export { PROVIDER_GROUPS, CHANNEL_GROUPS, ALL_PROVIDERS, ALL_CHANNELS };
export type { FieldDef, ProviderDef, ChannelDef };

// ═══════════════════════════════════════════════════════════════════
// Wizard Steps
// ═══════════════════════════════════════════════════════════════════

type Step =
  | "deploy_mode"
  | "docker"
  | "provider"
  | "provider_creds"
  | "channels"
  | "channel_creds"
  | "ai"
  | "launch";

const STEP_LABELS: { step: Step; label: string; icon: React.ReactNode }[] = [
  { step: "deploy_mode", label: "Deploy", icon: <Terminal className="h-4 w-4" /> },
  { step: "docker", label: "Docker", icon: <Rocket className="h-4 w-4" /> },
  { step: "provider", label: "Provider", icon: <Car className="h-4 w-4" /> },
  { step: "provider_creds", label: "Credentials", icon: <Key className="h-4 w-4" /> },
  { step: "channels", label: "Channels", icon: <MessageSquare className="h-4 w-4" /> },
  { step: "channel_creds", label: "Channel Config", icon: <Shield className="h-4 w-4" /> },
  { step: "ai", label: "AI", icon: <Key className="h-4 w-4" /> },
  { step: "launch", label: "Launch", icon: <Check className="h-4 w-4" /> },
];

// ═══════════════════════════════════════════════════════════════════
// Component
// ═══════════════════════════════════════════════════════════════════

type AiMode = "cloud" | "command" | "gemma";
type CloudProvider = "anthropic" | "openai" | "google";

const CLOUD_PROVIDERS: {
  id: CloudProvider;
  name: string;
  keyLabel: string;
  envKey: string;
}[] = [
  { id: "anthropic", name: "Anthropic Claude", keyLabel: "Anthropic API key (sk-ant-...)", envKey: "ANTHROPIC_API_KEY" },
  { id: "openai", name: "OpenAI", keyLabel: "OpenAI API key (sk-...)", envKey: "OPENAI_API_KEY" },
  { id: "google", name: "Google Gemini", keyLabel: "Google AI API key", envKey: "GOOGLE_AI_API_KEY" },
];

type LaunchPhase =
  | "idle"
  | "writing_env"
  | "starting_services"
  | "downloading_model"
  | "health_check"
  | "desktop_auth"
  | "provider_auth"
  | "otp_input"
  | "otp_submitting"
  | "done"
  | "error";

export default function SetupWizard() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [step, setStep] = useState<Step>("deploy_mode");
  const [deployMode, setDeployMode] = useState<"docker" | "local">("docker");
  const [installDir, setInstallDir] = useState<string>("");
  const [localInstallLog, setLocalInstallLog] = useState<string[]>([]);
  const [selectedProvider, setSelectedProvider] = useState<string | null>(null);
  const [selectedChannels, setSelectedChannels] = useState<Set<string>>(new Set());
  const [channelsNeedingCreds, setChannelsNeedingCreds] = useState<string[]>([]);
  const [channelCredIndex, setChannelCredIndex] = useState(0);
  const [formValues, setFormValues] = useState<Record<string, string>>({});
  const [aiMode, setAiMode] = useState<AiMode>("cloud");
  const [cloudProvider, setCloudProvider] = useState<CloudProvider>("anthropic");
  const [cloudModel, setCloudModel] = useState("");
  const [availableModels, setAvailableModels] = useState<AiModel[]>([]);
  const [modelsLoading, setModelsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Launch phase tracking
  const [launchPhase, setLaunchPhase] = useState<LaunchPhase>("idle");
  const [otpDestination, setOtpDestination] = useState<string | null>(null);
  const [otpCode, setOtpCode] = useState("");
  const [otpAttempts, setOtpAttempts] = useState(0);
  const [otpError, setOtpError] = useState<string | null>(null);
  const [otpTimeoutAt, setOtpTimeoutAt] = useState<number | null>(null);
  const [teslaAuthCompletedInSetup, setTeslaAuthCompletedInSetup] = useState(false);
  const [providerConfiguredInSetup, setProviderConfiguredInSetup] = useState(false);
  const desktopSecretRef = useRef("");

  const dockerCheck = useDockerCheck();
  const dockerStart = useDockerStart();
  const auth = useAuthStore();

  const provider = useMemo(
    () => ALL_PROVIDERS.find((p) => p.slug === selectedProvider),
    [selectedProvider],
  );
  const channelList = useMemo(
    () =>
      Array.from(selectedChannels)
        .map((slug) => ALL_CHANNELS.find((c) => c.slug === slug))
        .filter(Boolean) as ChannelDef[],
    [selectedChannels],
  );
  const channelCredList = useMemo(
    () =>
      channelsNeedingCreds
        .map((slug) => ALL_CHANNELS.find((c) => c.slug === slug))
        .filter(Boolean) as ChannelDef[],
    [channelsNeedingCreds],
  );
  const currentChannelCred = channelCredList[channelCredIndex];

  const setField = (key: string, value: string) => {
    setFormValues((prev) => ({ ...prev, [key]: value }));
  };

  const toggleChannel = (slug: string) => {
    setSelectedChannels((prev) => {
      const next = new Set(prev);
      if (next.has(slug)) next.delete(slug);
      else next.add(slug);
      return next;
    });
  };

  const cloudProviderDef = CLOUD_PROVIDERS.find((p) => p.id === cloudProvider)!;
  const cloudApiKey = formValues[cloudProviderDef.envKey] ?? "";

  const isOptionalField = (field: FieldDef): boolean => {
    const text = `${field.label} ${field.hint ?? ""}`.toLowerCase();
    return text.includes("optional");
  };

  const hasExistingFieldValue = (
    field: FieldDef,
    existingValues: Record<string, string>,
  ): boolean => {
    const current = (formValues[field.key] ?? "").trim();
    const plain = (existingValues[field.key] ?? "").trim();
    const encrypted = (existingValues[`${field.key}_ENCRYPTED`] ?? "").trim();
    const fallback = (field.default ?? "").trim();

    return Boolean(current || plain || encrypted || fallback);
  };

  const hasRequiredProviderCredentials = useMemo(() => {
    if (!selectedProvider || selectedProvider === "demo") return true;
    if (!provider) return false;
    if (selectedProvider === "tesla_personal") return teslaAuthCompletedInSetup;

    const requiredFields = provider.fields.filter((field) => !isOptionalField(field));
    return requiredFields.every((field) => {
      const value = (formValues[field.key] ?? field.default ?? "").trim();
      return value.length > 0;
    });
  }, [selectedProvider, provider, teslaAuthCompletedInSetup, formValues]);

  // Pre-populate selectedChannels from existing .env ENABLE_* flags on mount.
  // Runs inside the same mount effect (below) once installDir is known so that
  // local mode reads from ~/uniclaw-local/.env rather than the repo .env.
  const restoreEnabledChannels = useCallback(
    async (deployModeArg: "docker" | "local", installDirArg: string) => {
      const enableKeys = ALL_CHANNELS.map((ch) => `ENABLE_${ch.slug.toUpperCase()}`);
      try {
        const existing =
          deployModeArg === "local" && installDirArg
            ? await invoke<Record<string, string>>("local_read_env_values", {
                installDir: installDirArg,
                keys: enableKeys,
              })
            : await invoke<Record<string, string>>("read_env_values", { keys: enableKeys });
        const enabled = ALL_CHANNELS
          .filter((ch) => existing[`ENABLE_${ch.slug.toUpperCase()}`] === "true")
          .map((ch) => ch.slug);
        if (enabled.length > 0) {
          setSelectedChannels((prev) => {
            const next = new Set(prev);
            enabled.forEach((slug) => next.add(slug));
            return next;
          });
        }
      } catch {
        // Silently fail if .env doesn't exist yet (fresh setup)
      }
    },
    [],
  ); // eslint-disable-line react-hooks/exhaustive-deps

  // Clear setup-complete when entering wizard (allows re-running setup)
  useEffect(() => {
    (async () => {
      // Invalidate the cache so React Query refetches
      queryClient.invalidateQueries({ queryKey: ["setup-complete"] });
      // Also clear setup_complete from store so useSetupCheck reads false when it refetches
      const store = await load("app-state.json");
      await store.set("setup_complete", false);
      await store.save();
      // Restore previous deploy_mode and install_dir so re-runs don't start blank
      const savedDeployMode = (await store.get("deploy_mode")) as "docker" | "local" | null;
      const savedInstallDir = (await store.get("install_dir")) as string | null;
      const resolvedMode = savedDeployMode ?? "docker";
      const resolvedDir = savedInstallDir ?? "";
      if (savedDeployMode) setDeployMode(resolvedMode);
      if (savedInstallDir) setInstallDir(resolvedDir);
      // Restore enabled channels AFTER install_dir is known so local mode reads
      // from the installation .env rather than the repo .env.
      await restoreEnabledChannels(resolvedMode, resolvedDir);
    })();
  }, [queryClient, restoreEnabledChannels]); // eslint-disable-line react-hooks/exhaustive-deps

  // Fetch models when provider or API key changes (debounced)
  useEffect(() => {
    const timer = setTimeout(async () => {
      setModelsLoading(true);
      try {
        const models = await fetchProviderModels(cloudProvider, cloudApiKey);
        setAvailableModels(models);
        // Auto-select first model if current selection is empty or not in list
        if (models.length > 0 && !models.some((m) => m.id === cloudModel)) {
          setCloudModel(models[0].id);
        }
      } catch {
        setAvailableModels([]);
      } finally {
        setModelsLoading(false);
      }
    }, cloudApiKey ? 500 : 0);
    return () => clearTimeout(timer);
  }, [cloudProvider, cloudApiKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Pre-fill form with existing credentials when provider is selected
  useEffect(() => {
    const prefillProvider = async () => {
      if (!selectedProvider || selectedProvider === "demo") return;
      const prov = provider;
      if (!prov) return;

      const keys = prov.fields.map((f) => f.key);
      if (keys.length === 0) return;

      try {
        const existingValues =
          deployMode === "local" && installDir
            ? await invoke<Record<string, string>>("local_read_env_values", {
                installDir,
                keys,
              })
            : await invoke<Record<string, string>>("read_env_values", { keys });
        setFormValues((prev) => ({ ...prev, ...existingValues }));
      } catch {
        // Silently fail if .env doesn't exist yet
      }
    };
    prefillProvider();
  }, [selectedProvider, provider, deployMode, installDir]);

  // Pre-fill form with existing credentials when channels are selected
  useEffect(() => {
    const prefillChannels = async () => {
      if (channelList.length === 0) return;

      const keys = channelList.flatMap((ch) => ch.fields.map((f) => f.key));
      if (keys.length === 0) return;

      try {
        const existingValues =
          deployMode === "local" && installDir
            ? await invoke<Record<string, string>>("local_read_env_values", {
                installDir,
                keys,
              })
            : await invoke<Record<string, string>>("read_env_values", { keys });
        setFormValues((prev) => ({ ...prev, ...existingValues }));
      } catch {
        // Silently fail if .env doesn't exist yet
      }
    };
    prefillChannels();
  }, [channelList, deployMode, installDir]);

  const showProviderCredentialsStep =
    selectedProvider !== "demo" && (provider?.fields.length ?? 0) > 0;
  const visibleStepLabels = STEP_LABELS.filter((s) => {
    if (s.step === "provider_creds" && !showProviderCredentialsStep) return false;
    if (s.step === "docker" && deployMode === "local") return false;
    return true;
  });
  const stepIndex = visibleStepLabels.findIndex((s) => s.step === step);

  const goBack = () => {
    if (step === "channel_creds" && channelCredIndex > 0) {
      setChannelCredIndex(channelCredIndex - 1);
      return;
    }
    const steps: Step[] = visibleStepLabels.map((s) => s.step);
    let prevIdx = stepIndex - 1;
    // Skip channel_creds if no channels selected
    if (steps[prevIdx] === "channel_creds" && channelCredList.length === 0) prevIdx--;
    if (prevIdx >= 0) setStep(steps[prevIdx]);
  };

  const finalizeLaunch = useCallback(async (secret: string) => {
    const store = await load("app-state.json");
    await store.set("setup_complete", true);
    await store.set("oauth_client_id", "desktop");
    await store.set("deploy_mode", deployMode);
    await store.set("install_dir", deployMode === "local" ? installDir : "");
    const encrypted = await invoke<string>("encrypt_store_value", { value: secret });
    await store.set("oauth_client_secret", encrypted);
    await store.save();
    queryClient.setQueryData(["setup-complete"], true);
    navigate("/");
  }, [deployMode, installDir, navigate, queryClient]);

  const handleLaunch = async () => {
    setError(null);
    setLaunchPhase("writing_env");

    try {
      // Generate secrets
      const apiToken = await invoke<string>("generate_random_hex", { length: 32 });
      const jwtSecret = await invoke<string>("generate_random_hex", { length: 32 });
      const zeroClawSecret = await invoke<string>("generate_random_hex", { length: 32 });
      const alexaSecret = await invoke<string>("generate_random_hex", { length: 32 });
      const googleSecret = await invoke<string>("generate_random_hex", { length: 32 });
      const commandRouterSecret = await invoke<string>("generate_random_hex", { length: 32 });
      const desktopSecret = await invoke<string>("generate_random_hex", { length: 32 });
      desktopSecretRef.current = desktopSecret;

      // Build env entries
      const entries: Record<string, string> = { ...formValues };

      // Core
      entries["VEHICLE_API_TOKEN"] = apiToken;
      entries["VEHICLE_SERVICE_URL"] = deployMode === "local"
        ? "http://127.0.0.1:8100"
        : "http://vehicle-service:8100";
      entries["DEMO_ENABLED"] = selectedProvider === "demo" ? "true" : "false";

      // OAuth
      entries["OAUTH_JWT_SECRET"] = jwtSecret;
      entries["OAUTH_ZEROCLAW_CLIENT_ID"] = "zeroclaw";
      entries["OAUTH_ZEROCLAW_CLIENT_SECRET"] = zeroClawSecret;
      entries["OAUTH_ALEXA_CLIENT_ID"] = "alexa";
      entries["OAUTH_ALEXA_CLIENT_SECRET"] = alexaSecret;
      entries["OAUTH_GOOGLE_HOME_CLIENT_ID"] = "google-home";
      entries["OAUTH_GOOGLE_HOME_CLIENT_SECRET"] = googleSecret;
      entries["OAUTH_COMMAND_ROUTER_CLIENT_ID"] = "command-router";
      entries["OAUTH_COMMAND_ROUTER_CLIENT_SECRET"] = commandRouterSecret;
      entries["OAUTH_DESKTOP_CLIENT_ID"] = "desktop";
      entries["OAUTH_DESKTOP_CLIENT_SECRET"] = desktopSecret;

      // AI mode
      if (aiMode === "cloud") {
        entries["AI_MODE"] = cloudProvider;
        if (cloudModel) {
          entries["AI_MODEL"] = cloudModel;
        }
      } else {
        entries["AI_MODE"] = aiMode;
      }
      if (aiMode === "gemma") {
        entries["OLLAMA_MODEL"] = "gemma2:2b";
      }

      // Channel enables (default all false, then set selected to true)
      for (const ch of ALL_CHANNELS) {
        const envKey = `ENABLE_${ch.slug.toUpperCase()}`;
        entries[envKey] = selectedChannels.has(ch.slug) ? "true" : "false";
      }

      // Tesla Personal Account uses cached token - no credentials needed

      // Write .env and start services
      setLaunchPhase("starting_services");

      if (deployMode === "local") {
        // Stop Docker first so it doesn't hold port 8100
        try { await invoke("docker_stop"); } catch { /* Docker may not be running — ignore */ }

        // Clear previous log lines, then subscribe to streaming output
        setLocalInstallLog([]);
        const unlisten = await listen<string>("local-install-output", (event) => {
          setLocalInstallLog((prev) => [...prev, event.payload]);
        });
        try {
          await invoke("local_install_run", { installDir, entries });
        } finally {
          unlisten();
        }

        // Start the local services now that install-local.sh has finished setup
        const startOutput = await invoke<string>("local_start", { installDir });
        if (startOutput) {
          setLocalInstallLog((prev) => [...prev, "", "── bin/start ──", ...startOutput.split("\n")]);
        }
      } else {
        // Docker path
        await invoke("write_env_file", { entries });
        await invoke("docker_stop");
        const profiles: string[] = aiMode === "command" ? ["command"] : aiMode === "gemma" ? ["gemma"] : [];
        await dockerStart.mutateAsync({ build: true, profiles: profiles.length > 0 ? profiles : undefined });
      }

      // For gemma mode, show model download phase (Ollama pulls on first start)
      if (aiMode === "gemma") {
        setLaunchPhase("downloading_model");
      }

      // Health check — up to 90 attempts × 2 s = 3 min
      setLaunchPhase("health_check");
      let healthy = false;
      for (let attempt = 0; attempt < 90; attempt++) {
        await new Promise((r) => setTimeout(r, 2000));
        try {
          const ok = deployMode === "local"
            ? await invoke<boolean>("local_health_check")
            : await invoke<boolean>("api_health_check");
          if (ok) { healthy = true; break; }
        } catch { /* service not ready yet */ }
      }
      if (!healthy) {
        // Surface the log so the user can see what went wrong
        const logSnippet = deployMode === "local"
          ? await invoke<string>("local_tail_log", { installDir, lines: 40 }).catch(() => "")
          : "";
        throw new Error(
          "Services did not become healthy within 3 minutes." +
          (logSnippet ? `\n\nvehicle-service.log (last 40 lines):\n${logSnippet}` : "")
        );
      }

      // Desktop OAuth
      setLaunchPhase("desktop_auth");
      auth.clear(); // Discard any stale token from a previous session before re-authenticating
      await auth.authenticate("desktop", desktopSecret);
      const authState = useAuthStore.getState();
      if (!authState.token) {
        throw new Error(authState.error || "Authentication failed — services may still be starting");
      }
      const token = authState.token;

      // Provider authentication
      if (selectedProvider === "demo") {
        setLaunchPhase("done");
        await finalizeLaunch(desktopSecret);
        return;
      }

      setLaunchPhase("provider_auth");
      const providerId = selectedProvider!;

      // Tesla Personal: authenticate from setup flow using in-app Tesla OAuth
      if (providerId === "tesla_personal") {
        try {
          const teslaStatus = await fetchProviderAuthStatus(token, providerId).catch(() => null);
          if (!teslaStatus?.authenticated) {
            if (teslaAuthCompletedInSetup) {
              const launchTeslaAuth = await authenticateTeslaPersonal(token).catch(() => null);
              if (launchTeslaAuth?.status !== "authenticated") {
                await authenticateTeslaPersonalAutomated(token);
              }
            } else {
              await authenticateTeslaPersonalAutomated(token);
            }
          }

          const postAuthStatus = await fetchProviderAuthStatus(token, providerId).catch(() => null);
          if (!postAuthStatus?.authenticated) {
            throw new Error("Tesla authentication did not complete. Please retry sign-in.");
          }

          setLaunchPhase("done");
          await finalizeLaunch(desktopSecret);
          return;
        } catch (e) {
          throw new Error(
            `Tesla authentication failed: ${e instanceof ApiError ? e.message : String(e)}`,
          );
        }
      }

      // Tesla Fleet API: run app registration then OAuth authorization_code flow
      if (providerId === "tesla_fleet") {
        try {
          // Step 1: Register app with Fleet API (idempotent)
          const regResult = await registerTeslaFleetApp(token);

          // Step 2: If we already have a token (re-run), just poll for auth
          if (regResult.has_access_token) {
            for (let poll = 0; poll < 10; poll++) {
              await new Promise((r) => setTimeout(r, 2000));
              const status = await fetchProviderAuthStatus(token, providerId).catch(() => null);
              if (status?.authenticated) {
                setLaunchPhase("done");
                await finalizeLaunch(desktopSecret);
                return;
              }
            }
          }

          // Step 3: No stored token — open Tesla sign-in window
          const { authorization_url } = await getTeslaFleetOAuthUrl(token);

          // Open the Fleet OAuth window and wait for callback event
          const callbackUrl = await new Promise<string>((resolve, reject) => {
            let unlisten: (() => void) | null = null;
            const timeout = setTimeout(() => {
              if (unlisten) unlisten();
              reject(new Error("Tesla sign-in timed out after 5 minutes."));
            }, 5 * 60 * 1000);

            import("@tauri-apps/api/event").then(({ listen }) => {
              listen<{ callback_url: string }>("tesla-fleet-oauth-callback", (event) => {
                clearTimeout(timeout);
                if (unlisten) unlisten();
                resolve(event.payload.callback_url);
              }).then((fn) => { unlisten = fn; });
            });

            import("@tauri-apps/api/core").then(({ invoke }) => {
              invoke("start_tesla_fleet_oauth_window", { authorizationUrl: authorization_url })
                .catch((e: unknown) => {
                  clearTimeout(timeout);
                  if (unlisten) unlisten();
                  reject(new Error(`Failed to open Tesla sign-in window: ${e}`));
                });
            });
          });

          // Step 4: Exchange code for token via backend
          const result = await submitTeslaFleetCallback(token, callbackUrl);
          if (result.status !== "authenticated") {
            throw new Error("Tesla Fleet API sign-in did not complete. Please retry.");
          }

          // Step 5: Persist the token to the host .env so it survives service restarts.
          // In local mode the service reads from <installDir>/.env — write there directly.
          // In Docker mode the .env is mounted read-only inside the container so the
          // host app must write it via the generic write_env_file command.
          const envEntries: Record<string, string> = {
            TESLA_ACCESS_TOKEN: result.access_token,
          };
          if (result.refresh_token) {
            envEntries["TESLA_REFRESH_TOKEN"] = result.refresh_token;
          }
          const { invoke: inv } = await import("@tauri-apps/api/core");
          if (deployMode === "local") {
            await inv("local_write_env_entries", { installDir, entries: envEntries });
            // Restart the service so it picks up the new token from .env.
            // The in-memory registry is already updated by the callback, but a
            // restart guarantees the token is loaded fresh on every subsequent start.
            await inv("local_start", { installDir }).catch(() => {});
          } else {
            await inv("write_env_file", { entries: envEntries });
          }

          setLaunchPhase("done");
          await finalizeLaunch(desktopSecret);
          return;
        } catch (e) {
          throw new Error(
            `Tesla Fleet API setup failed: ${e instanceof ApiError ? e.message : String(e)}`,
          );
        }
      }

      // Backend auto-triggers login on startup — poll status first
      for (let poll = 0; poll < 15; poll++) {
        await new Promise((r) => setTimeout(r, 2000));
        try {
          const status = await fetchProviderAuthStatus(token, providerId);
          if (status.authenticated) {
            setLaunchPhase("done");
            await finalizeLaunch(desktopSecret);
            return;
          }
          if (status.otp_pending) {
            setOtpDestination(status.otp_destination);
            setOtpTimeoutAt(Date.now() + 5 * 60 * 1000);
            setLaunchPhase("otp_input");
            return; // Pause — user must enter OTP
          }
          if (status.login_error) {
            throw new Error(`Provider login failed: ${status.login_error}`);
          }
        } catch (e) {
          if (e instanceof ApiError && poll < 10) continue;
          if (!(e instanceof ApiError)) throw e;
        }
      }

      // Fallback: explicitly trigger login
      try {
        const loginResult = await triggerProviderLogin(token, providerId);
        if (loginResult.status === "authenticated") {
          setLaunchPhase("done");
          await finalizeLaunch(desktopSecret);
          return;
        }
        if (loginResult.status === "otp_pending") {
          setOtpDestination(loginResult.otp_destination ?? null);
          setOtpTimeoutAt(Date.now() + 5 * 60 * 1000);
          setLaunchPhase("otp_input");
          return;
        }
      } catch (e) {
        throw new Error(`Provider login failed: ${e instanceof ApiError ? e.message : String(e)}`);
      }

      // Provider authenticated without OTP
      setLaunchPhase("done");
      await finalizeLaunch(desktopSecret);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setLaunchPhase("error");
    }
  };

  const handleOtpSubmit = async () => {
    const token = useAuthStore.getState().token;
    if (!token || !selectedProvider) return;

    const trimmed = otpCode.trim();
    if (!/^\d{4,8}$/.test(trimmed)) {
      setOtpError("Enter a 4\u20138 digit code");
      return;
    }

    if (otpTimeoutAt && Date.now() > otpTimeoutAt) {
      setOtpError("OTP entry timed out. Please restart setup.");
      setLaunchPhase("error");
      setError("OTP verification timed out after 5 minutes");
      return;
    }

    setOtpError(null);
    setLaunchPhase("otp_submitting");

    try {
      const result = await submitProviderOtp(token, selectedProvider, trimmed);

      if (result.status === "authenticated") {
        setLaunchPhase("done");
        await finalizeLaunch(desktopSecretRef.current);
        return;
      }

      // status === "processing" — poll for auth
      for (let i = 0; i < 5; i++) {
        await new Promise((r) => setTimeout(r, 2000));
        const status = await fetchProviderAuthStatus(token, selectedProvider);
        if (status.authenticated) {
          setLaunchPhase("done");
          await finalizeLaunch(desktopSecretRef.current);
          return;
        }
      }

      // Not authenticated after polling — re-trigger login for fresh OTP
      const nextAttempts = otpAttempts + 1;
      setOtpAttempts(nextAttempts);
      setOtpCode("");

      if (nextAttempts >= 3) {
        setOtpError("Maximum attempts reached (3/3). Please restart setup.");
        setLaunchPhase("error");
        setError("OTP verification failed after 3 attempts");
      } else {
        // Backend clears otp_pending after failed code — re-trigger login
        // to start a new OTP flow before letting user retry
        try {
          const loginResult = await triggerProviderLogin(token, selectedProvider);
          if (loginResult.status === "authenticated") {
            setLaunchPhase("done");
            await finalizeLaunch(desktopSecretRef.current);
            return;
          }
          if (loginResult.otp_destination) {
            setOtpDestination(loginResult.otp_destination);
          }
          setOtpTimeoutAt(Date.now() + 5 * 60 * 1000);
        } catch {
          // If re-login fails, still let user see retry UI
        }
        setOtpError(`Code not verified. ${3 - nextAttempts} attempt(s) remaining. A new code has been sent.`);
        setLaunchPhase("otp_input");
      }
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : String(e);
      const nextAttempts = otpAttempts + 1;
      setOtpAttempts(nextAttempts);
      setOtpCode("");

      if (nextAttempts >= 3) {
        setOtpError("Maximum attempts reached.");
        setLaunchPhase("error");
        setError(`OTP verification failed: ${msg}`);
      } else {
        // Backend clears otp_pending after failed code — re-trigger login
        try {
          const loginResult = await triggerProviderLogin(token, selectedProvider);
          if (loginResult.status === "authenticated") {
            setLaunchPhase("done");
            await finalizeLaunch(desktopSecretRef.current);
            return;
          }
          if (loginResult.otp_destination) {
            setOtpDestination(loginResult.otp_destination);
          }
          setOtpTimeoutAt(Date.now() + 5 * 60 * 1000);
        } catch {
          // If re-login fails, still let user see retry UI
        }
        setOtpError(`${msg} \u2014 ${3 - nextAttempts} attempt(s) remaining. A new code has been sent.`);
        setLaunchPhase("otp_input");
      }
    }
  };

  return (
    <div className="flex min-h-screen bg-gray-950">
      {/* Sidebar stepper */}
      <aside className="flex w-64 flex-col border-r border-gray-800 bg-gray-900 p-6">
        <div className="mb-8 flex items-center gap-2">
          <Car className="h-6 w-6 text-brand" />
          <span className="text-lg font-semibold">UniClaw Setup</span>
        </div>
        <nav className="space-y-1">
          {visibleStepLabels.map((s, i) => {
            const isCurrent = s.step === step;
            const isDone = i < stepIndex;
            return (
              <div
                key={s.step}
                className={`flex items-center gap-3 rounded-lg px-3 py-2 text-sm ${
                  isCurrent
                    ? "bg-brand/10 font-medium text-brand"
                    : isDone
                      ? "text-gray-400"
                      : "text-gray-600"
                }`}
              >
                <span
                  className={`flex h-6 w-6 items-center justify-center rounded-full text-xs ${
                    isDone
                      ? "bg-brand/20 text-brand"
                      : isCurrent
                        ? "bg-brand text-white"
                        : "bg-gray-800 text-gray-500"
                  }`}
                >
                  {isDone ? <Check className="h-3 w-3" /> : i + 1}
                </span>
                {s.label}
              </div>
            );
          })}
        </nav>
      </aside>

      {/* Main content */}
      <main className="flex flex-1 flex-col overflow-y-auto p-8">
        <div className="mx-auto w-full max-w-2xl space-y-6">
          {error && (
            <div className="rounded-lg border border-red-800 bg-red-950 px-4 py-3 text-sm text-red-300">
              {error}
              <button onClick={() => setError(null)} className="ml-2 underline">
                Dismiss
              </button>
            </div>
          )}

          {/* ── Step 0: Deploy Mode Selection ────────── */}
          {step === "deploy_mode" && (
            <StepCard
              title="Deployment Mode"
              description="Choose how to run UniClaw on this machine."
            >
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                {/* Docker option */}
                <button
                  onClick={() => setDeployMode("docker")}
                  className={`flex flex-col items-center gap-2 rounded-xl border-2 p-5 text-left transition-colors ${
                    deployMode === "docker"
                      ? "border-blue-500 bg-blue-50 dark:bg-blue-950"
                      : "border-gray-200 hover:border-gray-300 dark:border-gray-700"
                  }`}
                >
                  <Rocket className="h-7 w-7 text-blue-500" />
                  <span className="font-semibold">Docker</span>
                  <span className="text-center text-xs text-gray-500">
                    Recommended — runs everything in containers. Requires Docker Desktop.
                  </span>
                </button>

                {/* Local option */}
                <button
                  onClick={() => setDeployMode("local")}
                  className={`flex flex-col items-center gap-2 rounded-xl border-2 p-5 text-left transition-colors ${
                    deployMode === "local"
                      ? "border-green-500 bg-green-50 dark:bg-green-950"
                      : "border-gray-200 hover:border-gray-300 dark:border-gray-700"
                  }`}
                >
                  <Terminal className="h-7 w-7 text-green-500" />
                  <span className="font-semibold">Local (no Docker)</span>
                  <span className="text-center text-xs text-gray-500">
                    Runs natively with Python. No Docker required. Rust recommended for AI chat.
                  </span>
                </button>
              </div>

              {/* Directory picker when local mode */}
              {deployMode === "local" && (
                <div className="mt-4 space-y-2">
                  <label className="block text-sm font-medium">Installation directory</label>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={installDir}
                      onChange={(e) => setInstallDir(e.target.value)}
                      placeholder={`${typeof window !== "undefined" ? "~" : ""}/uniclaw-local`}
                      className="flex-1 rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-600 dark:bg-gray-800"
                    />
                    <button
                      onClick={async () => {
                        const picked = await invoke<string | null>("local_pick_dir");
                        if (picked) setInstallDir(picked);
                      }}
                      className="flex items-center gap-1 rounded-lg border border-gray-300 px-3 py-2 text-sm hover:bg-gray-50 dark:border-gray-600 dark:hover:bg-gray-700"
                    >
                      <Folder className="h-4 w-4" />
                      Browse
                    </button>
                  </div>
                  <p className="text-xs text-gray-500">
                    The virtual environment, data, logs, and helper scripts will be placed here.
                    Source code stays in the app bundle.
                  </p>
                </div>
              )}

              <NavButtons
                onNext={() => setStep(deployMode === "docker" ? "docker" : "provider")}
                nextDisabled={deployMode === "local" && installDir.trim() === ""}
                nextLabel="Continue"
              />
            </StepCard>
          )}

          {/* ── Step 1: Docker Check ─────────────────── */}
          {step === "docker" && (
            <StepCard title="Docker Check" description="Verifying Docker is installed and running.">
              {dockerCheck.isLoading && (
                <StatusLine
                  icon={<Loader2 className="h-4 w-4 animate-spin" />}
                  text="Checking Docker..."
                />
              )}
              {dockerCheck.data && (
                <div className="space-y-2">
                  <StatusLine
                    ok={dockerCheck.data.docker_running}
                    text={
                      dockerCheck.data.docker_running
                        ? "Docker is running"
                        : "Docker is not running"
                    }
                  />
                  <StatusLine
                    ok={dockerCheck.data.compose_available}
                    text={
                      dockerCheck.data.compose_available
                        ? `Compose v${dockerCheck.data.compose_version}`
                        : "Docker Compose not found"
                    }
                  />
                </div>
              )}
              <NavButtons
                onNext={() => setStep("provider")}
                nextDisabled={
                  !dockerCheck.data?.docker_running || !dockerCheck.data?.compose_available
                }
              />
            </StepCard>
          )}

          {/* ── Step 2: Provider Selection ────────────── */}
          {step === "provider" && (
            <StepCard
              title="Select Vehicle Provider"
              description="Choose your vehicle's connected service."
            >
              <div className="max-h-[420px] space-y-5 overflow-y-auto pr-1">
                {PROVIDER_GROUPS.map((group) => (
                  <div key={group.label}>
                    <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-gray-500">
                      {group.label}
                    </h4>
                    <div className="grid grid-cols-2 gap-2">
                      {group.providers.map((p) => (
                        <button
                          key={p.slug}
                          onClick={() => setSelectedProvider(p.slug)}
                          className={`rounded-lg border px-3 py-2 text-left text-sm transition-colors ${
                            selectedProvider === p.slug
                              ? "border-brand bg-brand/10 text-brand"
                              : "border-gray-700 text-gray-300 hover:border-gray-600 hover:bg-gray-800/50"
                          }`}
                        >
                          {p.name}
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
              <NavButtons
                onBack={goBack}
                onNext={async () => {
                  if (selectedProvider === "demo" || provider?.fields.length === 0) {
                    if (selectedProvider === "tesla_personal") {
                      try {
                        let apiReady = await invoke<boolean>("api_health_check").catch(() => false);
                        if (!apiReady) {
                          await dockerStart.mutateAsync({ build: false });
                          for (let attempt = 0; attempt < 20; attempt++) {
                            await new Promise((r) => setTimeout(r, 1000));
                            apiReady = await invoke<boolean>("api_health_check").catch(() => false);
                            if (apiReady) break;
                          }
                        }
                        if (apiReady) {
                          let token = useAuthStore.getState().getToken();
                          if (!token) {
                            const store = await load("app-state.json");
                            const savedClientId = (await store.get("oauth_client_id")) as string | null;
                            const savedClientSecret = (await store.get("oauth_client_secret")) as string | null;
                            if (savedClientId && savedClientSecret) {
                              const decryptedSecret = await invoke<string>("decrypt_store_value", { token: savedClientSecret });
                              await useAuthStore.getState().authenticate(savedClientId, decryptedSecret);
                              token = useAuthStore.getState().getToken();
                            }
                          }

                          if (!token) {
                            try {
                              const envValues = await invoke<Record<string, string>>(
                                "read_env_values",
                                {
                                  keys: ["OAUTH_DESKTOP_CLIENT_ID", "OAUTH_DESKTOP_CLIENT_SECRET"],
                                },
                              );
                              const envClientId = (envValues["OAUTH_DESKTOP_CLIENT_ID"] || "").trim();
                              const envClientSecret = (envValues["OAUTH_DESKTOP_CLIENT_SECRET"] || "").trim();
                              if (envClientId && envClientSecret) {
                                await useAuthStore.getState().authenticate(envClientId, envClientSecret);
                                token = useAuthStore.getState().getToken();
                              }
                            } catch {
                              // Continue without blocking; Tesla auth will run during Launch.
                            }
                          }

                          if (token) {
                            await authenticateTeslaPersonalAutomated(token, true);
                            setTeslaAuthCompletedInSetup(true);
                          }
                          setProviderConfiguredInSetup(true);
                        } else {
                          throw new Error("Vehicle service is not ready yet. Please retry in a few seconds.");
                        }
                      } catch (e) {
                        setError(e instanceof Error ? e.message : String(e));
                        return;
                      }
                    } else {
                      setProviderConfiguredInSetup(true);
                    }
                    setStep("channels");
                  } else {
                    if (provider) {
                      for (const f of provider.fields) {
                        if (f.default && !formValues[f.key]) {
                          setField(f.key, f.default);
                        }
                      }
                    }
                    setStep("provider_creds");
                  }
                }}
                nextDisabled={!selectedProvider}
              />
            </StepCard>
          )}

          {/* ── Step 3: Provider Credentials ──────────── */}
          {step === "provider_creds" && provider && (
            <StepCard
              title={`${provider.name} Credentials`}
              description="Enter your account credentials for this provider."
            >
              <div className="space-y-4">
                {provider.fields.map((field) => (
                  <FieldInput
                    key={field.key}
                    field={field}
                    value={formValues[field.key] ?? field.default ?? ""}
                    onChange={(v) => setField(field.key, v)}
                  />
                ))}
              </div>
              <NavButtons
                onBack={goBack}
                onNext={async () => {
                  const missingRequired = provider.fields.filter((field) => {
                    if (isOptionalField(field)) return false;
                    const value = (formValues[field.key] ?? field.default ?? "").trim();
                    return value.length === 0;
                  });

                  if (missingRequired.length > 0) {
                    setError(`Please fill required provider fields: ${missingRequired.map((f) => f.label).join(", ")}`);
                    return;
                  }

                  setProviderConfiguredInSetup(true);
                  setStep("channels");
                }}
              />
            </StepCard>
          )}

          {/* ── Step 4: Channel Selection ─────────────── */}
          {step === "channels" && (
            <StepCard
              title="Messaging Channels"
              description="Select one or more channels for vehicle control via chat."
            >
              <div className="max-h-[380px] space-y-5 overflow-y-auto pr-1">
                {CHANNEL_GROUPS.map((group) => (
                  <div key={group.label}>
                    <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-gray-500">
                      {group.label}
                    </h4>
                    <div className="grid grid-cols-2 gap-2">
                      {group.channels.map((ch) => (
                        <button
                          key={ch.slug}
                          onClick={() => toggleChannel(ch.slug)}
                          className={`rounded-lg border px-3 py-2 text-left text-sm transition-colors ${
                            selectedChannels.has(ch.slug)
                              ? "border-brand bg-brand/10 text-brand"
                              : "border-gray-700 text-gray-300 hover:border-gray-600 hover:bg-gray-800/50"
                          }`}
                        >
                          {ch.name}
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
              <NavButtons
                onBack={goBack}
                onNext={async () => {
                  if (channelList.length > 0) {
                    for (const ch of channelList) {
                      for (const f of ch.fields) {
                        if (f.default && !formValues[f.key]) {
                          setField(f.key, f.default);
                        }
                      }
                    }

                    try {
                      const envKeys = new Set<string>();
                      for (const ch of channelList) {
                        for (const field of ch.fields) {
                          envKeys.add(field.key);
                          envKeys.add(`${field.key}_ENCRYPTED`);
                        }
                      }

                      const existingValues =
                      deployMode === "local" && installDir
                        ? await invoke<Record<string, string>>("local_read_env_values", {
                            installDir,
                            keys: Array.from(envKeys),
                          })
                        : await invoke<Record<string, string>>("read_env_values", {
                            keys: Array.from(envKeys),
                          });

                      const needingCreds = channelList
                        .filter((ch) =>
                          ch.fields.some(
                            (field) => !isOptionalField(field) && !hasExistingFieldValue(field, existingValues),
                          ),
                        )
                        .map((ch) => ch.slug);

                      setChannelsNeedingCreds(needingCreds);

                      if (needingCreds.length > 0) {
                        setChannelCredIndex(0);
                        setStep("channel_creds");
                      } else {
                        setStep("ai");
                      }
                    } catch {
                      setChannelsNeedingCreds(channelList.map((ch) => ch.slug));
                      setChannelCredIndex(0);
                      setStep("channel_creds");
                    }
                  } else {
                    setChannelsNeedingCreds([]);
                    setStep("ai");
                  }
                }}
                nextLabel={
                  channelList.length === 0 && providerConfiguredInSetup && hasRequiredProviderCredentials
                    ? "Skip"
                    : "Next"
                }
                nextDisabled={
                  channelList.length === 0 && (!providerConfiguredInSetup || !hasRequiredProviderCredentials)
                }
              />
              {selectedChannels.has("telegram") ? (
                <p className="text-xs text-gray-500">
                  Telegram credentials are reused automatically. If your bot token and allowed user are already
                  configured, Telegram config is skipped.
                </p>
              ) : (
                <p className="text-xs text-gray-500">
                  Saved channel credentials are reused automatically. If required values are already configured,
                  channel config is skipped.
                </p>
              )}
            </StepCard>
          )}

          {/* ── Step 5: Channel Credentials ───────────── */}
          {step === "channel_creds" && currentChannelCred && (
            <StepCard
              title={`${currentChannelCred.name} Config`}
              description={`Channel ${channelCredIndex + 1} of ${channelList.length}`}
            >
              <div className="space-y-4">
                {currentChannelCred.fields.map((field) => (
                  <FieldInput
                    key={field.key}
                    field={field}
                    value={formValues[field.key] ?? field.default ?? ""}
                    onChange={(v) => setField(field.key, v)}
                  />
                ))}
              </div>
              <NavButtons
                onBack={goBack}
                onNext={() => {
                  if (channelCredIndex < channelCredList.length - 1) {
                    setChannelCredIndex(channelCredIndex + 1);
                  } else {
                    setStep("ai");
                  }
                }}
              />
            </StepCard>
          )}

          {/* ── Step 6: AI ────────────────────────────── */}
          {step === "ai" && (
            <StepCard
              title="AI Mode"
              description="Choose how UniClaw processes commands from your channels."
            >
              <div className="grid gap-3">
                <ModeCard
                  selected={aiMode === "cloud"}
                  onClick={() => setAiMode("cloud")}
                  icon={<Sparkles className="h-5 w-5" />}
                  title="Cloud AI"
                  badge="Recommended"
                  description="Natural language understanding via cloud LLM. Supports Anthropic, OpenAI, and Google."
                />
                <ModeCard
                  selected={aiMode === "command"}
                  onClick={() => setAiMode("command")}
                  icon={<Terminal className="h-5 w-5" />}
                  title="Command Mode"
                  badge="Free"
                  description="Numbered menu system. No LLM, no API key, zero cost."
                />
                <ModeCard
                  selected={aiMode === "gemma"}
                  onClick={() => setAiMode("gemma")}
                  icon={<Cpu className="h-5 w-5" />}
                  title="Local AI (Gemma 2B)"
                  badge="Private"
                  description="Runs locally via Ollama. No API costs, ~1.5 GB download, ~4 GB RAM."
                />
              </div>

              {aiMode === "cloud" && (
                <div className="mt-4 space-y-4">
                  {/* Provider dropdown */}
                  <div>
                    <label className="mb-1 block text-sm font-medium text-gray-300">
                      Provider
                    </label>
                    <select
                      value={cloudProvider}
                      onChange={(e) => setCloudProvider(e.target.value as CloudProvider)}
                      className="w-full rounded-lg border border-gray-600 bg-gray-800 px-3 py-2 text-sm text-gray-200"
                    >
                      {CLOUD_PROVIDERS.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </select>
                  </div>

                  {/* API key */}
                  <FieldInput
                    field={{
                      key: cloudProviderDef.envKey,
                      label: cloudProviderDef.keyLabel,
                      type: "password",
                    }}
                    value={cloudApiKey}
                    onChange={(v) => setField(cloudProviderDef.envKey, v)}
                  />

                  {/* Model dropdown */}
                  <div>
                    <label className="mb-1 block text-sm font-medium text-gray-300">
                      Model
                    </label>
                    {modelsLoading ? (
                      <div className="flex items-center gap-2 py-2 text-sm text-gray-400">
                        <Loader2 className="h-4 w-4 animate-spin" /> Loading models...
                      </div>
                    ) : availableModels.length > 0 ? (
                      <select
                        value={cloudModel}
                        onChange={(e) => setCloudModel(e.target.value)}
                        className="w-full rounded-lg border border-gray-600 bg-gray-800 px-3 py-2 text-sm text-gray-200"
                      >
                        {availableModels.map((m) => (
                          <option key={m.id} value={m.id}>
                            {m.display_name}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <p className="py-2 text-sm text-gray-500">
                        Enter an API key to load available models
                      </p>
                    )}
                  </div>
                </div>
              )}

              <NavButtons
                onBack={goBack}
                onNext={() => setStep("launch")}
                nextLabel={
                  aiMode === "cloud" && !cloudApiKey && providerConfiguredInSetup && hasRequiredProviderCredentials
                    ? "Skip"
                    : "Next"
                }
                nextDisabled={
                  aiMode === "cloud" && !cloudApiKey && (!providerConfiguredInSetup || !hasRequiredProviderCredentials)
                }
              />
            </StepCard>
          )}

          {/* ── Step 7: Launch ────────────────────────── */}
          {step === "launch" && (
            <StepCard
              title="Review & Launch"
              description="We'll generate secrets, write your .env, and start services."
            >
              {/* Review summary */}
              <div className="space-y-3 text-sm">
                <div className="flex justify-between rounded-lg bg-gray-800/50 px-4 py-2">
                  <span className="text-gray-400">Provider</span>
                  <span className="font-medium">{provider?.name ?? "Demo mode"}</span>
                </div>
                <div className="flex justify-between rounded-lg bg-gray-800/50 px-4 py-2">
                  <span className="text-gray-400">Channels</span>
                  <span className="font-medium">
                    {channelList.length > 0
                      ? channelList.map((c) => c.name).join(", ")
                      : "None"}
                  </span>
                </div>
                <div className="flex justify-between rounded-lg bg-gray-800/50 px-4 py-2">
                  <span className="text-gray-400">AI Mode</span>
                  <span className="font-medium">
                    {aiMode === "cloud"
                      ? cloudApiKey
                        ? `${cloudProviderDef.name}${cloudModel ? ` (${availableModels.find((m) => m.id === cloudModel)?.display_name ?? cloudModel})` : ""}`
                        : `${cloudProviderDef.name} (no key)`
                      : aiMode === "command"
                        ? "Command Mode"
                        : "Local AI (Gemma 2B)"}
                  </span>
                </div>
                {launchPhase === "idle" && (
                  <p className="text-xs text-gray-500">
                    API token, JWT secret, and OAuth credentials will be auto-generated.
                  </p>
                )}
              </div>

              {/* Phase progress */}
              {launchPhase !== "idle" && (
                <div className="space-y-2 pt-2">
                  <PhaseRow phase="writing_env" current={launchPhase} label="Writing configuration" />
                  <PhaseRow
                    phase="starting_services"
                    current={launchPhase}
                    label={deployMode === "local" ? "Installing local services" : "Starting Docker services"}
                  />
                  {aiMode === "gemma" && (
                    <PhaseRow phase="downloading_model" current={launchPhase} label="Downloading Gemma 2B model" />
                  )}
                  <PhaseRow phase="health_check" current={launchPhase} label="Waiting for services" />
                  <PhaseRow phase="desktop_auth" current={launchPhase} label="Desktop authentication" />
                  {selectedProvider !== "demo" && (
                    <PhaseRow
                      phase="provider_auth"
                      current={launchPhase}
                      label={`Authenticating ${provider?.name ?? "provider"}`}
                    />
                  )}
                </div>
              )}

              {/* Local install log (streaming output) */}
              {deployMode === "local" && localInstallLog.length > 0 && (
                <div className="mt-3 max-h-40 overflow-y-auto rounded-lg border border-gray-700 bg-gray-950 p-3 font-mono text-xs text-gray-300">
                  {localInstallLog.map((line, i) => (
                    <div key={i}>{line}</div>
                  ))}
                </div>
              )}

              {/* OTP input form */}
              {(launchPhase === "otp_input" || launchPhase === "otp_submitting") && (
                <div className="mt-4 space-y-3 rounded-lg border border-yellow-800 bg-yellow-950/30 p-4">
                  <p className="text-sm text-yellow-200">
                    A verification code was sent
                    {otpDestination ? ` via ${otpDestination.toLowerCase()}` : ""}.
                    Enter it below.
                  </p>
                  {otpError && (
                    <p className="text-sm text-red-400">{otpError}</p>
                  )}
                  <div className="flex gap-2">
                    <input
                      type="text"
                      inputMode="numeric"
                      pattern="\d*"
                      maxLength={8}
                      value={otpCode}
                      onChange={(e) => setOtpCode(e.target.value.replace(/\D/g, ""))}
                      placeholder="Enter code"
                      disabled={launchPhase === "otp_submitting"}
                      className="flex-1 rounded-lg border border-gray-600 bg-gray-800 px-3 py-2 text-sm text-gray-200 placeholder-gray-600"
                      autoFocus
                    />
                    <button
                      onClick={handleOtpSubmit}
                      disabled={launchPhase === "otp_submitting" || otpCode.length < 4}
                      className="rounded-lg bg-brand px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-brand-dark disabled:opacity-50"
                    >
                      {launchPhase === "otp_submitting" ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : (
                        "Verify"
                      )}
                    </button>
                  </div>
                  <p className="text-xs text-gray-500">
                    Attempt {otpAttempts + 1} of 3
                    {otpTimeoutAt && (
                      <> &middot; <OtpCountdown deadline={otpTimeoutAt} onExpired={() => {
                        setOtpError("OTP entry timed out.");
                        setLaunchPhase("error");
                        setError("OTP verification timed out after 5 minutes");
                                        }} /></>
                    )}
                  </p>
                </div>
              )}

              {/* Done */}
              {launchPhase === "done" && (
                <div className="mt-4 flex items-center gap-2 text-sm text-green-400">
                  <Check className="h-4 w-4" /> Setup complete! Redirecting...
                </div>
              )}

              {/* Error */}
              {error && launchPhase === "error" && (
                <div className="mt-4 rounded-lg border border-red-800 bg-red-950/30 p-3 space-y-2">
                  {error.split("\n").map((line, i) =>
                    line.startsWith("vehicle-service.log") ? (
                      <p key={i} className="text-xs font-semibold text-red-300">{line}</p>
                    ) : (
                      <p key={i} className={`text-sm ${i === 0 ? "text-red-400" : "font-mono text-xs text-red-300/80"}`}>{line || "\u00a0"}</p>
                    )
                  )}
                </div>
              )}

              {/* Launch button */}
              {launchPhase === "idle" && (
                <button
                  onClick={handleLaunch}
                  className="mt-4 flex w-full items-center justify-center gap-2 rounded-lg bg-brand px-4 py-3 text-sm font-medium text-white transition-colors hover:bg-brand-dark"
                >
                  <Rocket className="h-4 w-4" /> Launch UniClaw
                </button>
              )}
            </StepCard>
          )}
        </div>
      </main>
    </div>
  );
}

// ═══════════════════════════════════════════════════════════════════
// Sub-components
// ═══════════════════════════════════════════════════════════════════

function StepCard({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children: React.ReactNode;
}) {
  return (
    <div className="space-y-5 rounded-xl border border-gray-800 bg-gray-900 p-6">
      <div>
        <h2 className="text-lg font-semibold">{title}</h2>
        <p className="text-sm text-gray-400">{description}</p>
      </div>
      {children}
    </div>
  );
}

function ModeCard({
  selected,
  onClick,
  icon,
  title,
  badge,
  description,
}: {
  selected: boolean;
  onClick: () => void;
  icon: React.ReactNode;
  title: string;
  badge: string;
  description: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex items-start gap-3 rounded-lg border p-4 text-left transition-colors ${
        selected
          ? "border-brand bg-brand/10"
          : "border-gray-700 bg-gray-800/50 hover:border-gray-600"
      }`}
    >
      <div
        className={`mt-0.5 rounded-lg p-2 ${
          selected ? "bg-brand/20 text-brand" : "bg-gray-700 text-gray-400"
        }`}
      >
        {icon}
      </div>
      <div className="flex-1">
        <div className="flex items-center gap-2">
          <span className="font-medium">{title}</span>
          <span
            className={`rounded-full px-2 py-0.5 text-xs ${
              selected
                ? "bg-brand/20 text-brand"
                : "bg-gray-700 text-gray-400"
            }`}
          >
            {badge}
          </span>
        </div>
        <p className="mt-1 text-xs text-gray-400">{description}</p>
      </div>
      <div
        className={`mt-1 h-4 w-4 shrink-0 rounded-full border-2 ${
          selected ? "border-brand bg-brand" : "border-gray-600"
        }`}
      >
        {selected && (
          <Check className="h-3 w-3 text-white" style={{ margin: "-1px" }} />
        )}
      </div>
    </button>
  );
}

function StatusLine({
  ok,
  text,
  icon,
}: {
  ok?: boolean;
  text: string;
  icon?: React.ReactNode;
}) {
  return (
    <div className="flex items-center gap-2 text-sm">
      {icon ?? (
        <span
          className={`inline-block h-2 w-2 rounded-full ${ok ? "bg-success" : "bg-danger"}`}
        />
      )}
      <span className={ok === false ? "text-danger" : "text-gray-300"}>{text}</span>
    </div>
  );
}

export function FieldInput({
  field,
  value,
  onChange,
}: {
  field: FieldDef;
  value: string;
  onChange: (v: string) => void;
}) {
  if (field.type === "select" && field.options) {
    return (
      <div>
        <label className="mb-1 block text-sm font-medium text-gray-300">{field.label}</label>
        <select
          value={value || field.default || ""}
          onChange={(e) => onChange(e.target.value)}
          className="w-full rounded-lg border border-gray-600 bg-gray-800 px-3 py-2 text-sm text-gray-200"
        >
          {field.options.map((opt) => (
            <option key={opt} value={opt}>
              {opt}
            </option>
          ))}
        </select>
        {field.hint && <p className="mt-1 text-xs text-gray-500">{field.hint}</p>}
      </div>
    );
  }

  return (
    <div>
      <label className="mb-1 block text-sm font-medium text-gray-300">{field.label}</label>
      <input
        type={field.type === "password" ? "password" : "text"}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={field.default || ""}
        className="w-full rounded-lg border border-gray-600 bg-gray-800 px-3 py-2 text-sm text-gray-200 placeholder-gray-600"
      />
      {field.hint && <p className="mt-1 text-xs text-gray-500">{field.hint}</p>}
    </div>
  );
}

function NavButtons({
  onBack,
  onNext,
  nextDisabled,
  nextLabel = "Next",
}: {
  onBack?: () => void;
  onNext: () => void;
  nextDisabled?: boolean;
  nextLabel?: string;
}) {
  return (
    <div className="flex items-center justify-between pt-2">
      {onBack ? (
        <button
          onClick={onBack}
          className="inline-flex items-center gap-1 text-sm text-gray-400 transition-colors hover:text-gray-200"
        >
          <ChevronLeft className="h-4 w-4" /> Back
        </button>
      ) : (
        <div />
      )}
      <button
        onClick={onNext}
        disabled={nextDisabled}
        className="inline-flex items-center gap-2 rounded-lg bg-brand px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-brand-dark disabled:opacity-50"
      >
        {nextLabel} <ChevronRight className="h-4 w-4" />
      </button>
    </div>
  );
}

// ── Launch phase progress ────────────────────────────────────────

const PHASE_ORDER: LaunchPhase[] = [
  "writing_env",
  "starting_services",
  "health_check",
  "desktop_auth",
  "provider_auth",
];

function PhaseRow({
  phase,
  current,
  label,
}: {
  phase: LaunchPhase;
  current: LaunchPhase;
  label: string;
}) {
  const pi = PHASE_ORDER.indexOf(phase);
  const ci = PHASE_ORDER.indexOf(current);
  const pastProviderAuth =
    current === "done" ||
    current === "otp_input" ||
    current === "otp_submitting";
  const effectiveCi = pastProviderAuth ? PHASE_ORDER.length : ci;
  const isDone = pi >= 0 && pi < effectiveCi;
  const isCurrent = pi === ci;

  return (
    <div className="flex items-center gap-2 text-sm">
      {isDone ? (
        <Check className="h-4 w-4 text-green-400" />
      ) : isCurrent ? (
        <Loader2 className="h-4 w-4 animate-spin text-brand" />
      ) : (
        <span className="inline-block h-4 w-4 rounded-full border border-gray-600" />
      )}
      <span
        className={
          isDone
            ? "text-gray-400"
            : isCurrent
              ? "text-gray-200"
              : "text-gray-600"
        }
      >
        {label}
      </span>
    </div>
  );
}

// ── OTP countdown timer ──────────────────────────────────────────

function OtpCountdown({
  deadline,
  onExpired,
}: {
  deadline: number;
  onExpired: () => void;
}) {
  const [remaining, setRemaining] = useState(() =>
    Math.max(0, deadline - Date.now()),
  );
  const onExpiredRef = useRef(onExpired);
  onExpiredRef.current = onExpired;

  useEffect(() => {
    const interval = setInterval(() => {
      const left = Math.max(0, deadline - Date.now());
      setRemaining(left);
      if (left === 0) {
        clearInterval(interval);
        onExpiredRef.current();
      }
    }, 1000);
    return () => clearInterval(interval);
  }, [deadline]);

  const mins = Math.floor(remaining / 60_000);
  const secs = Math.floor((remaining % 60_000) / 1000);
  return (
    <span>
      {mins}:{secs.toString().padStart(2, "0")} remaining
    </span>
  );
}
