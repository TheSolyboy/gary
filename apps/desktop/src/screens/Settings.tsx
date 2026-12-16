/**
 * Settings: one page per section, picked in a grouped list on the left (`#/settings/<id>`).
 * What Gary does (the default model and effort, features, memory, tools, provider keys) is the
 * daemon's config, changed through /v1/config; how this app or page looks and moves is kept
 * here. Settings > Features lists every on/off from lib/features.ts.
 */

import { saveFile } from "../lib/saveFile";
import {
  Suspense,
  lazy,
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Icon, Spinner } from "../components/Icons";
import { EffortPicker, ModelPicker, forgetModels } from "../components/Pickers";
import { Quiff } from "../components/Quiff";
import { TopBar, hostOf } from "../components/Shell";
import { UpdatesSection } from "../components/Updates";
import type {
  ConfigState,
  Connection,
  GateAnswer,
  GateDecision,
  GateSettings,
  Health,
  Status,
  TrustEntry,
  VaultState,
} from "../lib/api";
import {
  ATTACH_API,
  MEMORY_EDIT_API,
  MIN_API,
  VOICE_MODEL_API,
  VOICE_FOUR_API,
  VOICE_THREE_API,
  VOICE_USAGE_API,
  type SpeechModelInfo,
  type VoiceInfo,
  type VoiceSettings,
  type VoiceUsage,
} from "../lib/api";
import { useGary } from "../lib/context";
import { cacheKey, invalidate, peek, put } from "../lib/cache";
import { MOTION_SETTINGS, useBigMotionSetting, useMotion, useMotionSetting } from "../lib/motion";
import { FEATURES, blockedBy, whenItApplies } from "../lib/features";
import {
  GATE_MAX,
  GATE_MIN,
  GATE_PROVIDERS,
  GATE_STEP,
  decisionChip,
  keyLabel,
  keyMissing,
  providerNote,
  scoreText,
  sliderValue,
  verdict,
} from "../lib/gate";
import { useCached } from "../lib/hooks";
import { usePref } from "../lib/prefs";
import { WEB } from "../lib/target";
import { useUpdates } from "../lib/updates";
import { hasThemes, tookList, useWorn } from "../lib/themes";
import { DEFAULT_ID } from "../lib/theme";
import { OWN_LOOK, themeName } from "../lib/themeLabel";
import { ThemePreview } from "../components/ThemePreview";
import { agentToolsNote, modelLabel } from "../lib/strings";
import { transportName } from "../lib/transport";
import { VISUALIZERS, visualizerId, type VisualizerId } from "../lib/visualizers";
import { voiceKey } from "../lib/voice";
import { AUTO_EFFORT, SAME_AS_CHAT, voiceModelChoices } from "../lib/voiceWho";
import { playClip } from "../lib/voiceAudio";
import { ConnectionForm } from "./ConnectionForm";
import { part } from "../lib/parts";
import { AUTO, AUTO_MEASURED, AUTO_MEASURED_ON, autoLine, hasAuto } from "../lib/auto";
import { AutoUsage } from "../components/AutoUsage";
import { KEEP_CLIPS_HINT, KEEP_CLIPS_LABEL, hearingModelHint, hearingModelName, keyTerms, keyTermsHint, keyTermsText } from "../lib/voiceHearing";

// The iPhone app's pairing code (and its QR library) only in the app: the web UI has no token.
// The mode is compared here, not through WEB, so the web build drops the import entirely.
const PairingCode =
  import.meta.env.MODE === "web"
    ? null
    : lazy(() =>
        import("../components/PairingCode").then((m) => ({
          default: m.PairingCode,
        })),
      );

/** The web UI's version; the desktop app reads its own from Tauri (CI stamps 0.1.<build>). */
export const APP_VERSION = "0.1.0";

const KEYS: [string, string][] = [
  ["Search sessions", "Ctrl K"],
  ["Send", "Enter"],
  ["New line", "Shift Enter"],
  ["Stop a turn", "Esc"],
  ["Voice mode on or off", "Ctrl Shift Space"],
  ["Gary's own look in this window (the way back from a theme)", "Ctrl Shift 0"],
  ["In voice mode: stop him, or hold to talk", "Space"],
  ["Search memories", "/"],
  ["Zoom the constellation", "Scroll or pinch, + and −, 0 to fit"],
];

/** Motion: how much the memory cloud, Quiff and the rest move. Kept in this app or browser. */
export function MotionChoice() {
  const [motion, setMotion] = useMotionSetting();
  const hint = MOTION_SETTINGS.find((m) => m.value === motion)?.hint;
  return (
    <div className="seg-row" data-testid="motion-setting">
      <span>
        Motion
        <br />
        <span className="fine">{hint}</span>
      </span>
      <div className="seg" role="radiogroup" aria-label="Motion">
        {MOTION_SETTINGS.map((m) => (
          <button
            key={m.value}
            role="radio"
            aria-checked={motion === m.value}
            onClick={() => setMotion(m.value)}
            data-value={m.value}
          >
            {m.label}
          </button>
        ))}
      </div>
    </div>
  );
}

/** Big animations: the large set pieces, apart from Motion. Kept in this app or browser. */
export function BigMotionChoice() {
  const [big, setBig] = useBigMotionSetting();
  const moving = useMotion();
  const hint = !moving
    ? "Off while Motion is still"
    : big
      ? "The wave from Home, your message flying up, Quiff's jump, the memory dots"
      : "Left out. Everything small still moves";
  return (
    <div className="seg-row" data-testid="big-motion-setting">
      <span>
        Big animations
        <br />
        <span className="fine">{hint}</span>
      </span>
      <div className="seg" role="radiogroup" aria-label="Big animations">
        {[true, false].map((on) => (
          <button
            key={on ? "on" : "off"}
            role="radio"
            aria-checked={big === on}
            disabled={!moving}
            onClick={() => setBig(on)}
            data-value={on ? "on" : "off"}
          >
            {on ? "On" : "Off"}
          </button>
        ))}
      </div>
    </div>
  );
}

type Page = { id: string; label: string; needsConfig?: boolean };

/** The pages of Settings in groups, as the list on the left shows them. */
export function settingsGroups(
  editable: boolean,
  web: boolean,
  /** The daemon has Auto (API 34): its page is listed. Below that there is no trace of it. */
  auto = false,
): { title: string; pages: Page[] }[] {
  const config = (id: string, label: string): Page => ({
    id,
    label,
    needsConfig: true,
  });
  return [
    {
      title: "Gary",
      pages: editable
        ? [
            config("general", "General"),
            ...(auto ? [config("auto", "Auto")] : []),
            config("features", "Features"),
            config("agents", "Agents"),
            config("providers", "Providers"),
          ]
        : [],
    },
    {
      title: "Capabilities",
      pages: editable
        ? [
            config("memory", "Memory"),
            config("learning", "Learning"),
            config("tools", "Tools"),
            config("channels", "Channels"),
            config("voice", "Voice"),
            config("security", "Security"),
            config("trust-log", "Trust log"),
          ]
        : [],
    },
    {
      title: "App",
      pages: [
        { id: "appearance", label: "Appearance" },
        { id: "keys", label: "Keyboard shortcuts" },
        { id: "connection", label: web ? "Signed in" : "Connection" },
        ...(web ? [] : [{ id: "updates", label: "Updates" }]),
        { id: "about", label: "About" },
      ],
    },
  ].filter((group) => group.pages.length);
}

export function Settings({
  onConnected,
  expires,
  section,
}: {
  onConnected?: (
    connection: Connection,
    health: Health,
    status: Status,
  ) => void;
  /** The web UI: when its session cookie runs out (Unix seconds). */
  expires?: number;
  /** The page to show (`#/settings/<section>`); the first when unset or unknown. */
  section?: string;
}) {
  const { client, health } = useGary();
  const api = health.api ?? 1;
  const editable = api >= CONFIG_API;
  // every page opens with the settings as they were last read (lib/cache.ts), then reads them
  // again; whatever the daemon answers, after a change too, is kept for next time
  const key = cacheKey(client, "config");
  const [config, setConfig] = useState<ConfigState | null>(() => (editable ? (peek<ConfigState>(key) ?? null) : null));
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!editable) return;
    client.config().then(setConfig, (e: Error) => {
      // a cached copy stays on screen when the refresh fails
      if (!peek(key)) setProblem(e.message);
    });
  }, [client, editable, key]);

  useEffect(() => {
    if (config) put(key, config, { persist: true });
  }, [config, key]);

  /** Send one change to the daemon; the page shows what the daemon then holds. */
  const change = useCallback(
    async (changes: Record<string, unknown>) => {
      setBusy(true);
      setProblem(null);
      try {
        setConfig(await client.changeConfig(changes));
        // agents, their banks and models may have changed with it, and the recall gate
        invalidate(cacheKey(client, "agents"));
        invalidate(cacheKey(client, "banks"));
        invalidate(cacheKey(client, "gate"));
      } catch (error) {
        setProblem((error as Error).message);
      } finally {
        setBusy(false);
      }
    },
    [client],
  );
  const secret = useCallback(
    async (name: string, value: string | null) => {
      setProblem(null);
      try {
        setConfig(await client.setSecret(name, value));
      } catch (error) {
        setProblem((error as Error).message);
        throw error;
      }
    },
    [client],
  );

  const groups = settingsGroups(editable, WEB, hasAuto(api));
  const pages = groups.flatMap((group) => group.pages);
  const page = pages.find((p) => p.id === section) ?? pages[0];

  let body: ReactNode;
  if (page.needsConfig && !config) {
    body = !problem && (
      <section {...part("card")} className="glass">
        <Spinner /> Reading the settings…
      </section>
    );
  } else if (config && page.id === "general") {
    body = <GeneralSection config={config} change={change} />;
  } else if (config && page.id === "auto") {
    body = config.auto ? (
      <AutoSection config={config} change={change} busy={busy} />
    ) : (
      <TooOld id="auto" title="Auto" />
    );
  } else if (config && page.id === "features") {
    body = <FeaturesSection config={config} change={change} busy={busy} />;
  } else if (config && page.id === "agents") {
    body = config.agents ? (
      <AgentsSection config={config} change={change} />
    ) : (
      <TooOld id="agents" title="Agents" />
    );
  } else if (config && page.id === "providers") {
    body = <ProvidersSection config={config} change={change} secret={secret} />;
  } else if (config && page.id === "memory") {
    body = <MemorySection config={config} change={change} busy={busy} secret={secret} />;
  } else if (config && page.id === "learning") {
    body = <LearningSection config={config} change={change} busy={busy} />;
  } else if (config && page.id === "tools") {
    body = <ToolsSection config={config} change={change} />;
  } else if (config && page.id === "security") {
    body = config.trust ? (
      <SecuritySection config={config} change={change} />
    ) : (
      <TooOld id="security" title="Security" />
    );
  } else if (config && page.id === "trust-log") {
    body = config.trust ? <TrustLogSection /> : <TooOld id="trust-log" title="Trust log" />;
  } else if (config && page.id === "channels") {
    body = config.channels ? (
      <ChannelsSection
        config={config}
        change={change}
        secret={secret}
        refresh={setConfig}
      />
    ) : (
      <TooOld id="channels" title="Channels" />
    );
  } else if (config && page.id === "voice") {
    body = config.voice ? (
      <VoiceSection config={config} change={change} busy={busy} secret={secret} />
    ) : (
      <TooOld id="voice" title="Voice" />
    );
  } else if (page.id === "appearance") {
    body = <AppearanceSection />;
  } else if (page.id === "keys") {
    body = <KeysSection />;
  } else if (page.id === "connection") {
    body = <ConnectionSections onConnected={onConnected} expires={expires} />;
  } else if (!WEB && page.id === "updates") {
    body = (
      <div id="set-updates" data-testid="settings-updates">
        <UpdatesSection />
      </div>
    );
  } else {
    body = <AboutSection />;
  }

  return (
    <>
      <TopBar
        crumbs={
          <>
            <b>Settings</b>
            <span className="sl">/</span>
            <span>{page.label}</span>
          </>
        }
      />
      <div className="page settings">
        <div className="sset">
          <nav className="snav" aria-label="Settings sections">
            {groups.map((group) => (
              <div className="snav-g" key={group.title}>
                <h4>{group.title}</h4>
                {group.pages.map((p) => (
                  <a
                    key={p.id}
                    href={`#/settings/${p.id}`}
                    className={p.id === page.id ? "on" : undefined}
                    aria-current={p.id === page.id ? "page" : undefined}
                    data-testid={`settings-nav-${p.id}`}
                  >
                    {p.label}
                  </a>
                ))}
              </div>
            ))}
          </nav>
          <div
            className="set-body"
            data-testid="settings-page"
            data-page={page.id}
          >
            {config?.restart.length ? (
              <div className="banner" data-testid="restart-note">
                <Icon name="refresh" small />
                <span className="grow">
                  Restart gary serve to apply the change to{" "}
                  {config.restart.map(restartWords).join(" and ")}. The rest is
                  already in use.
                </span>
              </div>
            ) : null}
            {problem && (
              <div className="banner err" data-testid="settings-problem">
                <Icon name="x" small />
                <span className="grow">{problem}</span>
                <button {...part("button")} className="ab" onClick={() => setProblem(null)}>
                  Dismiss
                </button>
              </div>
            )}
            {!editable && (
              <p className="fine" style={{ marginBottom: 12 }}>
                This Gary (API {api}) cannot change its settings from here.
                Update Gary and restart gary serve to get the model, memory and
                tool settings on this page.
              </p>
            )}
            {body}
          </div>
        </div>
      </div>
    </>
  );
}

function TooOld({ id, title }: { id: string; title: string }) {
  return (
    <Section id={id} title={title}>
      <p className="fine">
        This Gary is too old for this page. Update Gary and restart gary serve.
      </p>
    </Section>
  );
}

/** The settings API came with attachments (API level 6). */
const CONFIG_API = ATTACH_API;

function restartWords(key: string): string {
  return key === "mcp_servers"
    ? "MCP servers"
    : key === "secrets"
      ? "keys"
      : key === "serve"
        ? "the web UI"
        : key;
}

function Section({
  id,
  title,
  intro,
  info,
  children,
}: {
  id: string;
  title: string;
  /** One line under the title. */
  intro?: ReactNode;
  /** The longer story, in a tooltip on the (i) after the line. */
  info?: string;
  children: ReactNode;
}) {
  return (
    <section {...part("card")} className="glass" id={`set-${id}`} data-testid={`settings-${id}`}>
      <h2>{title}</h2>
      {intro && (
        <p>
          {intro}
          {info && <Info text={info} />}
        </p>
      )}
      {children}
    </section>
  );
}

/** A small (i) with more words in its tooltip, so the page itself stays short. */
function Info({ text }: { text: string }) {
  return (
    <span className="sinfo" title={text} aria-label={text} role="img">
      <Icon name="info" small />
    </span>
  );
}

/** On a feature's own page while it is off: one line and the switch, instead of controls that
 * would do nothing. */
export function OffBar({
  name,
  what,
  on,
  onChange,
  testId,
}: {
  name: string;
  what: string;
  on: boolean;
  onChange: (on: boolean) => void;
  testId: string;
}) {
  return (
    <div className="foff" data-testid="feature-off">
      <span>
        <b>{name} is off.</b> {what}
      </span>
      <Switch
        on={on}
        label={`${name} on`}
        onChange={onChange}
        testId={testId}
      />
    </div>
  );
}

export function Switch({
  on,
  onChange,
  label,
  disabled,
  testId,
}: {
  on: boolean;
  onChange: (on: boolean) => void;
  label: string;
  disabled?: boolean;
  testId?: string;
}) {
  return (
    <button
      className={`switch${on ? " on" : ""}`}
      role="switch"
      aria-checked={on}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!on)}
      data-testid={testId}
    >
      <i />
    </button>
  );
}

/** The fallback models in order: each can be removed, and a model picker adds one. */
function FallbackList({
  models,
  onChange,
}: {
  models: string[];
  onChange: (models: string[]) => void;
}) {
  return (
    <div className="fallbacks" data-testid="fallback-list">
      {models.map((model, index) => (
        <span className="chip fbchip" key={model} title={model}>
          <em className="mono">{index + 1}</em>
          {modelLabel(model)}
          <button
            className="fbx"
            aria-label={`Remove ${modelLabel(model)}`}
            onClick={() => onChange(models.filter((m) => m !== model))}
          >
            <Icon name="x" small />
          </button>
        </span>
      ))}
      <ModelPicker
        model={models[models.length - 1] ?? ""}
        label={models.length ? "Add another" : "Add a model"}
        onPick={(model) => {
          if (!models.includes(model)) onChange([...models, model]);
        }}
      />
    </div>
  );
}

function Row({
  label,
  hint,
  wide,
  children,
}: {
  label: string;
  hint?: ReactNode;
  /** A long hint: it wraps beside the control instead of pushing the control to its own line. */
  wide?: boolean;
  children: ReactNode;
}) {
  return (
    <div className={wide ? "seg-row seg-wide" : "seg-row"}>
      <span>
        {label}
        {hint ? (
          <>
            <br />
            <span className="fine">{hint}</span>
          </>
        ) : null}
      </span>
      {children}
    </div>
  );
}

const PROVIDER_KEYS: [string, string][] = [
  ["ANTHROPIC_API_KEY", "Anthropic API key"],
  ["OPENAI_API_KEY", "OpenAI API key"],
  ["OPENROUTER_API_KEY", "OpenRouter API key"],
];

function GeneralSection({
  config,
  change,
}: {
  config: ConfigState;
  change: (changes: Record<string, unknown>) => Promise<void>;
}) {
  const { health } = useGary();
  const autoApi = hasAuto(health.api);
  const defaultAuto = autoApi && config.auto?.default === true;
  return (
    <Section
      id="general"
      title="General"
      intro="What a new chat starts with."
      info="A session can change its own model and effort; this is where a new one starts."
    >
      <Row
        label="Default model"
        hint={defaultAuto ? `Auto: ${autoLine(config.auto?.resolved)}. Settings > Auto changes them.` : undefined}
      >
        <ModelPicker
          key={config.providers?.subscription ?? "-"}
          model={defaultAuto ? AUTO : config.model}
          auto={autoApi && Boolean(config.auto)}
          testId="default-model-picker"
          onPick={(model) =>
            // Auto is "new chats start in Auto"; the default model itself stays what it was
            void change(
              model === AUTO
                ? { auto: { default: true } }
                : { model, ...(defaultAuto ? { auto: { default: false } } : {}) },
            ).then(forgetModels)
          }
        />
      </Row>
      <Row label="Default effort" hint="How hard the model thinks first.">
        <EffortPicker
          effort={config.effort}
          onPick={(effort) => void change({ effort })}
        />
      </Row>
      {config.fallback !== undefined && (
        <Row
          label="Fallback models"
          hint="Used in order when the model stays down."
        >
          <FallbackList
            models={config.fallback}
            onChange={(fallback) => void change({ fallback })}
          />
        </Row>
      )}
      {config.titles && <TitleSettings model={config.titles.model} change={change} />}
    </Section>
  );
}

/** Session titles: the small model that names a new chat from its first message, or off (the
 * first line of the message stays the title). */
function TitleSettings({
  model,
  change,
}: {
  model: string;
  change: (changes: Record<string, unknown>) => Promise<void>;
}) {
  return (
    <Row
      label="Session titles"
      hint={model ? "A small model names each new chat." : "Off: the first line of the message."}
    >
      <span className="srow-gap" data-testid="titles-model">
        <ModelPicker
          model={model}
          label={model ? undefined : "Off: first line of the message"}
          onPick={(picked) => void change({ titles: { model: picked } })}
        />
        {model && (
          <button
            {...part("button")} className="ab sm"
            onClick={() => void change({ titles: { model: "" } })}
            data-testid="titles-off"
          >
            Turn off
          </button>
        )}
      </span>
    </Row>
  );
}

/** Settings > Providers: the Claude plan, and the API keys of the providers Gary knows. */
function ProvidersSection({
  config,
  change,
  secret,
}: {
  config: ConfigState;
  change: (changes: Record<string, unknown>) => Promise<void>;
  secret: (name: string, value: string | null) => Promise<void>;
}) {
  return (
    <Section
      id="providers"
      title="Providers"
      intro="What pays for the models Gary runs."
    >
      <h3 className="ssub">Claude plan</h3>
      {config.providers ? (
        <SubscriptionRow providers={config.providers} change={change} />
      ) : (
        <p className="fine">
          Update Gary on the server to manage the subscription here.
        </p>
      )}
      <h3 className="ssub">
        API keys
        <Info text="Kept in the .env file of Gary's home, which only its owner can read. Gary never sends a key back, so this page only knows whether one is set." />
      </h3>
      {PROVIDER_KEYS.map(([name, label]) => (
        <SecretRow
          key={name}
          name={name}
          label={label}
          set={Boolean(config.secrets[name])}
          save={secret}
        />
      ))}
    </Section>
  );
}

/** The languages offered for speech to text (Automatic lets the provider tell). */
const VOICE_LANGUAGES: [string, string][] = [
  ["", "Automatic"],
  ["en", "English"],
  ["no", "Norwegian"],
  ["sv", "Swedish"],
  ["da", "Danish"],
  ["de", "German"],
  ["nl", "Dutch"],
  ["fr", "French"],
  ["es", "Spanish"],
  ["it", "Italian"],
  ["pt", "Portuguese"],
  ["pl", "Polish"],
  ["fi", "Finnish"],
  ["uk", "Ukrainian"],
  ["ja", "Japanese"],
  ["zh", "Chinese"],
];

/** Settings > Auto: which models answer in Auto, and what it did. The line says only what
 * docs/evals.md measured. */
function AutoSection({
  config,
  change,
  busy,
}: {
  config: ConfigState;
  change: (changes: Record<string, unknown>) => Promise<void>;
  busy: boolean;
}) {
  const { client } = useGary();
  const auto = config.auto!;
  const now = auto.resolved;
  const usage = useCached(cacheKey(client, "auto:usage"), () => client.usage(7), [client, auto.fast, auto.smart], 20_000);
  const used = usage.data?.auto;
  // the pickers read "Auto"'s line from the model list: it is read again after a change
  const send = (changes: Record<string, unknown>) => void change({ auto: changes }).then(forgetModels);
  return (
    <Section
      id="auto"
      title="Auto"
      intro="Pick Auto where you pick a model. A fast model answers each message, and hands the ones it judges hard to a smart model."
    >
      <p className="fine auto-measured" data-testid="auto-measured">
        {AUTO_MEASURED}
      </p>
      <p className="fine auto-measured" data-testid="auto-measured-on">
        {AUTO_MEASURED_ON}
      </p>
      <h3 className="ssub">Who answers</h3>
      <Row
        label="Fast model"
        wide
        hint={
          auto.fast
            ? "Answers first, and decides whether the message is for the smart model."
            : now.fast
              ? `Automatic: ${modelLabel(now.fast)}, the small model of the smart model's provider.`
              : "Automatic finds none for this provider. Choose one, or Auto cannot be picked."
        }
      >
        <ModelPicker
          model={auto.fast}
          choices={[{ value: "", label: now.fast ? `Automatic (${modelLabel(now.fast)})` : "Automatic" }]}
          testId="auto-fast-picker"
          onPick={(picked) => send({ fast: picked })}
        />
      </Row>
      <Row label="Fast model effort" hint="Lower is faster. Low unless you say otherwise.">
        <EffortPicker
          effort={auto.fast_effort || null}
          unset={`Automatic (${now.fast_effort || "low"})`}
          testId="auto-fast-effort"
          onPick={(picked) => send({ fast_effort: picked ?? "" })}
        />
      </Row>
      <Row
        label="Smart model"
        wide
        hint={
          auto.smart
            ? "Answers what the fast model hands over, and the messages you send to it."
            : `The default model, ${modelLabel(config.model)}, answers what the fast model hands over.`
        }
      >
        <ModelPicker
          model={auto.smart}
          choices={[{ value: "", label: `Default model (${modelLabel(config.model)})` }]}
          testId="auto-smart-picker"
          onPick={(picked) => send({ smart: picked })}
        />
      </Row>
      <Row label="Smart model effort" hint="How hard it thinks once a message is handed over.">
        <EffortPicker
          effort={auto.smart_effort || null}
          unset="Same as the chat"
          testId="auto-smart-effort"
          onPick={(picked) => send({ smart_effort: picked ?? "" })}
        />
      </Row>
      <Row label="New chats start in Auto" hint="Off: a new chat uses the default model, as before.">
        <Switch
          on={auto.default}
          disabled={busy || !now.fast}
          label="New chats start in Auto"
          onChange={(on) => send({ default: on })}
          testId="auto-default"
        />
      </Row>
      {used && (
        <>
          <h3 className="ssub">What it did</h3>
          <AutoUsage week={used.week} month={used.month} bare />
        </>
      )}
    </Section>
  );
}

/** Settings > Voice: on or off, the ElevenLabs key, the voice, the language, how it looks. */
function VoiceSection({
  config,
  change,
  busy,
  secret,
}: {
  config: ConfigState;
  change: (changes: Record<string, unknown>) => Promise<void>;
  busy: boolean;
  secret: (name: string, value: string | null) => Promise<void>;
}) {
  const { client, health } = useGary();
  const voice = config.voice as VoiceSettings;
  const keySet = Boolean(config.secrets.ELEVENLABS_API_KEY);
  // voice mode reads these as they were last seen: keep them in step with this page
  useEffect(() => put(voiceKey(client), voice, { persist: true }), [client, voice]);
  const three = (health.api ?? 1) >= VOICE_THREE_API;
  // the default voice follows the language he set (API 29: one checked in it)
  const voices = useCached(
    voice.ready ? cacheKey(client, `voice:voices:${keySet}:${voice.language}`) : null,
    () => client.voices(three ? voice.language : ""),
    [client, voice.ready, voice.language],
  );
  const models = useCached(
    voice.ready && three ? cacheKey(client, `voice:models:${keySet}`) : null,
    () => client.voiceModels(),
    [client, voice.ready],
  );
  const usage = useCached(
    voice.ready && (health.api ?? 1) >= VOICE_USAGE_API ? cacheKey(client, "voice:usage") : null,
    () => client.voiceUsage(),
    [client, voice.ready],
  );
  const [kind, setKind] = usePref("visualizer");
  const [bargeIn, setBargeIn] = usePref("bargeIn");
  const viz = visualizerId(kind);
  const list = voices.data?.voices ?? [];
  const fallback = list.find((v) => v.id === voices.data?.default);
  const chosen = list.find((v) => v.id === voice.voice);
  const inUse = voice.voice ? (chosen?.name ?? voice.voice) : (fallback?.name ?? "");
  return (
    <Section
      id="voice"
      title="Voice"
      intro="Talk with Gary in a chat. ElevenLabs turns your voice into text and the answer into speech; Gary's own model, memory and approvals do the rest."
      info="Your recording and the text to read aloud go to ElevenLabs through gary serve, which keeps the key. The apps never see it."
    >
      {voice.enabled ? (
        <Row label="Voice mode" hint="On. The mic button in a chat, or Ctrl Shift Space, starts it.">
          <Switch
            on
            disabled={busy}
            label="Voice mode"
            onChange={(on) => void change({ voice: { enabled: on } })}
            testId="voice-switch"
          />
        </Row>
      ) : (
        <OffBar
          name="Voice"
          what="The mic button in a chat says so and links here."
          on={false}
          onChange={(on) => void change({ voice: { enabled: on } })}
          testId="voice-switch"
        />
      )}
      <SecretRow name="ELEVENLABS_API_KEY" label="ElevenLabs API key" set={keySet} save={secret} />
      {voice.ready && (
        <>
          <h3 className="ssub">
            Voice
            <Info text="A preview speaks one short line, about 40 characters of your ElevenLabs credits." />
          </h3>
          <p className="fine" data-testid="voice-in-use">
            {inUse ? <>Speaking now: <b>{inUse}</b></> : voices.error ? voices.error.message : "Reading the voices…"}
          </p>
          <VoicePicker
            voices={list}
            chosen={voice.voice}
            fallback={fallback ?? null}
            disabled={busy}
            onPick={(id) => void change({ voice: { voice: id } })}
            preview={(v) => client.speak(`Hello, I am ${v.name}. This is how I sound.`, undefined, v.id, voice.language)}
          />
          {three && (
            <SpeechModelRow
              models={models.data?.models ?? null}
              error={models.error}
              chosen={voice.tts_model}
              language={voice.language}
              disabled={busy}
              onPick={(id) => void change({ voice: { tts_model: id } })}
            />
          )}
        </>
      )}
      <h3 className="ssub">Listening</h3>
      <Row
        label="Language"
        hint={
          three
            ? "What you speak. Automatic lets ElevenLabs tell; Gary answers, and his voice speaks, in the language it heard."
            : "What you speak. Automatic lets ElevenLabs tell; Gary answers in the language you used."
        }
      >
        <select
          className="finput"
          value={voice.language}
          disabled={busy}
          onChange={(e) => void change({ voice: { language: e.target.value } })}
          aria-label="Language"
          data-testid="voice-language"
        >
          {VOICE_LANGUAGES.map(([code, name]) => (
            <option key={code} value={code}>
              {name}
            </option>
          ))}
          {voice.language && !VOICE_LANGUAGES.some(([code]) => code === voice.language) && (
            <option value={voice.language}>{voice.language}</option>
          )}
        </select>
      </Row>
      {(health.api ?? 1) >= VOICE_FOUR_API && voice.stt_models && (
        <VoiceHearing voice={voice} change={change} busy={busy} />
      )}
      <VoiceWho voice={voice} change={change} busy={busy} chatModel={config.model} />
      {three && "trace" in voice && (
        <Row
          label="Keep a trace on Gary"
          wide
          hint="Each voice session's steps, timings, microphone levels and errors, kept on Gary under cache/voice-traces (the last 20 sessions), so a problem can be looked into from the server. Never your words or any sound."
        >
          <Switch
            on={voice.trace !== false}
            disabled={busy}
            label="Keep a trace on Gary"
            onChange={(on) => void change({ voice: { trace: on } })}
            testId="voice-trace"
          />
        </Row>
      )}
      <h3 className="ssub">This app</h3>
      <div className="seg-row" data-testid="voice-visualizer-setting">
        <span>
          Visualizer
          <br />
          <span className="fine">{VISUALIZERS[viz].about}</span>
        </span>
        <div className="seg" role="radiogroup" aria-label="Visualizer">
          {(Object.keys(VISUALIZERS) as VisualizerId[]).map((id) => (
            <button key={id} role="radio" aria-checked={viz === id} onClick={() => setKind(id)} data-value={id}>
              {VISUALIZERS[id].label}
            </button>
          ))}
        </div>
      </div>
      <Row
        label="Interrupt by talking"
        hint="Talk over Gary to stop him. Off: a tap, Space or Esc stops him. It learns how loud his voice comes back into your microphone; with loud speakers, headphones work best."
      >
        <Switch on={bargeIn} label="Interrupt by talking" onChange={setBargeIn} testId="voice-barge-in" />
      </Row>
      {voice.ready && (health.api ?? 1) >= VOICE_USAGE_API && (
        <>
          <h3 className="ssub">Credits</h3>
          <VoiceCredits usage={usage.data} error={usage.error} />
        </>
      )}
    </Section>
  );
}

/** How Gary hears you (API 31): the speech to text model, his key terms, kept recordings. */
export function VoiceHearing({
  voice,
  change,
  busy,
}: {
  voice: VoiceSettings;
  change: (changes: Record<string, unknown>) => Promise<void>;
  busy: boolean;
}) {
  const saved = keyTermsText(voice.key_terms ?? []);
  const [terms, setTerms] = useState(saved);
  useEffect(() => setTerms(saved), [saved]);
  const models = voice.stt_models ?? [];
  const changed = keyTermsText(keyTerms(terms)) !== saved;
  // a term the daemon refuses (too long, a bracket) is said at the top of the page, as any change
  const save = () => change({ voice: { key_terms: keyTerms(terms) } });
  return (
    <>
      <Row label="Hearing model" hint={hearingModelHint(voice.stt_model)} wide>
        <select
          className="finput"
          value={voice.stt_model}
          disabled={busy}
          onChange={(e) => void change({ voice: { stt_model: e.target.value } })}
          aria-label="Hearing model"
          data-testid="voice-stt-model"
        >
          {!models.includes(voice.stt_model) && <option value={voice.stt_model}>{hearingModelName(voice.stt_model)}</option>}
          {models.map((id) => (
            <option key={id} value={id}>
              {hearingModelName(id)}
            </option>
          ))}
        </select>
      </Row>
      <Row label="Key terms" hint={keyTermsHint(voice.auto_terms ?? [])} wide>
        <span className="vterms">
          <input
            className="finput"
            value={terms}
            placeholder="Haugesund, Karmøy"
            disabled={busy}
            onChange={(e) => setTerms(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && changed && void save()}
            aria-label="Key terms"
            data-testid="voice-key-terms"
          />
          {changed && (
            <button {...part("button", "button-primary")} className="ab vsend" disabled={busy} onClick={() => void save()} data-testid="voice-key-terms-save">
              Save
            </button>
          )}
        </span>
      </Row>
      <Row label={KEEP_CLIPS_LABEL} hint={KEEP_CLIPS_HINT} wide>
        <Switch
          on={voice.keep_clips === true}
          disabled={busy}
          label={KEEP_CLIPS_LABEL}
          onChange={(on) => void change({ voice: { keep_clips: on } })}
          testId="voice-keep-clips"
        />
      </Row>
    </>
  );
}

/** Who answers when you talk, and what they may do (API 28). */
export function VoiceWho({
  voice,
  change,
  busy,
  chatModel,
}: {
  voice: VoiceSettings;
  change: (changes: Record<string, unknown>) => Promise<void>;
  busy: boolean;
  chatModel: string;
}) {
  const { health } = useGary();
  if ((health.api ?? 1) < VOICE_MODEL_API || voice.read_only === undefined) {
    return (
      <>
        <h3 className="ssub">Who answers</h3>
        <p className="fine" data-testid="voice-who-old">
          This Gary is older than API level {VOICE_MODEL_API}. When you talk, the chat's own model answers and it may do
          what a typed message may. Update Gary and restart gary serve to give voice its own model and keep it to reading.
        </p>
      </>
    );
  }
  const model = voice.model ?? "";
  const effort = voice.effort || null;
  if ((health.api ?? 1) >= VOICE_THREE_API) {
    const fast = voice.fast?.[chatModel.split("/")[0]];
    const auto = model === "";
    const same = model === SAME_AS_CHAT;
    return (
      <>
        <h3 className="ssub">Who answers</h3>
        <Row
          label="Model"
          wide
          hint={
            auto
              ? fast
                ? `Automatic: a fast model of the chat's own provider answers when you talk, ${modelLabel(fast)} for ${modelLabel(chatModel)}, at ${effort ?? AUTO_EFFORT} effort. A chat on a provider without one talks on its own model.`
                : `Automatic: a fast model of the chat's own provider answers when you talk (Haiku for Claude). ${chatModel.split("/")[0] || "This provider"} has no small model Gary knows, so a chat on it talks on its own model.`
              : same
                ? "The chat's own model and effort answer when you talk, as a typed message would."
                : "Answers when you talk. A typed message in the same chat uses the chat's own model."
          }
        >
          <ModelPicker
            model={model}
            choices={voiceModelChoices(fast)}
            testId="voice-model-picker"
            onPick={(picked) => void change({ voice: { model: picked } })}
          />
        </Row>
        <Row
          label="Effort"
          hint={effort ? "How hard it thinks before it answers when you talk." : auto && fast ? "Low with the fast model. Lower is faster." : "The chat's own effort. Lower is faster."}
        >
          <EffortPicker
            effort={effort}
            unset="Automatic"
            testId="voice-effort-picker"
            onPick={(picked) => void change({ voice: { effort: picked ?? "" } })}
          />
        </Row>
        <ReadOnlyRow voice={voice} change={change} busy={busy} />
      </>
    );
  }
  return (
    <>
      <h3 className="ssub">Who answers</h3>
      <Row
        label="Model"
        hint={
          model
            ? "Answers when you talk. A typed message in the same chat uses the chat's own model."
            : `Answers when you talk: the chat's own model (${modelLabel(chatModel)} for a new chat). A fast model is a good choice here.`
        }
      >
        <ModelPicker
          model={model}
          unset="Same as the chat"
          testId="voice-model-picker"
          onPick={(picked) => void change({ voice: { model: picked } })}
        />
      </Row>
      <Row
        label="Effort"
        hint={effort ? "How hard it thinks before it answers when you talk." : "The chat's own effort. Lower is faster."}
      >
        <EffortPicker
          effort={effort}
          unset="Same as the chat"
          testId="voice-effort-picker"
          onPick={(picked) => void change({ voice: { effort: picked ?? "" } })}
        />
      </Row>
      <ReadOnlyRow voice={voice} change={change} busy={busy} />
    </>
  );
}

function ReadOnlyRow({
  voice,
  change,
  busy,
}: {
  voice: VoiceSettings;
  change: (changes: Record<string, unknown>) => Promise<void>;
  busy: boolean;
}) {
  return (
    <Row
      label="Voice may only read"
      wide
      hint="While you talk, Gary can look but not change anything: no file, setting or memory. Harder jobs go to a subagent on the chat's model, and you approve what it does on screen."
    >
      <Switch
        on={voice.read_only !== false}
        disabled={busy}
        label="Voice may only read"
        onChange={(on) => void change({ voice: { read_only: on } })}
        testId="voice-read-only"
      />
    </Row>
  );
}

/** Which speech model reads the answers aloud (API 29): the account's own list. */
function SpeechModelRow({
  models,
  error,
  chosen,
  language,
  disabled,
  onPick,
}: {
  models: SpeechModelInfo[] | null;
  error: Error | null;
  chosen: string;
  language: string;
  disabled: boolean;
  onPick: (id: string) => void;
}) {
  const list = models ?? [];
  const current = list.find((m) => m.id === chosen);
  const speaks = (m: SpeechModelInfo) => !language || !m.languages.length || m.languages.includes(language);
  return (
    <Row
      label="Speech model"
      wide
      hint={
        error
          ? error.message
          : current && !speaks(current)
            ? `${current.name} does not list the language you set. Pick one that does, or set the language to Automatic.`
            : "What makes Gary's voice. Eleven Flash v2.5 is the fastest one ElevenLabs lists for both Norwegian and English; try others with Hear above."
      }
    >
      <select
        className="finput"
        value={chosen}
        disabled={disabled || !models}
        onChange={(e) => onPick(e.target.value)}
        aria-label="Speech model"
        data-testid="voice-speech-model"
      >
        {!current && <option value={chosen}>{chosen}</option>}
        {list.map((m) => (
          <option key={m.id} value={m.id} title={m.description}>
            {m.name}
            {language && m.languages.length && !m.languages.includes(language) ? " (not your language)" : ""}
          </option>
        ))}
      </select>
    </Row>
  );
}

/** The voices of the account, the one in use marked, each with a preview. */
function VoicePicker({
  voices,
  chosen,
  fallback,
  disabled,
  onPick,
  preview,
}: {
  voices: VoiceInfo[];
  chosen: string;
  fallback: VoiceInfo | null;
  disabled: boolean;
  onPick: (id: string) => void;
  preview: (voice: VoiceInfo) => Promise<Response>;
}) {
  const [playing, setPlaying] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const play = async (voice: VoiceInfo) => {
    setPlaying(voice.id);
    setProblem(null);
    try {
      await playClip(await preview(voice));
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setPlaying((now) => (now === voice.id ? null : now));
    }
  };
  const rows: { id: string; voice: VoiceInfo | null }[] = [{ id: "", voice: fallback }, ...voices.map((v) => ({ id: v.id, voice: v }))];
  return (
    <div className="vpick" role="radiogroup" aria-label="Voice" data-testid="voice-picker">
      {rows.map(({ id, voice }) => {
        const labels = voice?.labels ? Object.values(voice.labels).slice(0, 3).join(", ") : "";
        return (
          <div className={`vpick-row${chosen === id ? " on" : ""}`} key={id || "default"} data-id={id}>
            <button
              className="vpick-pick"
              role="radio"
              aria-checked={chosen === id}
              disabled={disabled}
              onClick={() => onPick(id)}
            >
              <i aria-hidden="true" />
              <span>
                <b>{id ? voice?.name : "Automatic"}</b>
                <span className="fine">
                  {id
                    ? [voice?.category === "premade" ? "stock" : voice?.category, labels].filter(Boolean).join(" · ")
                    : fallback
                      ? `A stock voice: ${fallback.name}`
                      : "The account's first stock voice"}
                </span>
              </span>
            </button>
            {voice && (
              <button
                {...part("button")} className="ab"
                onClick={() => void play(voice)}
                disabled={playing !== null}
                aria-label={`Hear ${voice.name}`}
                data-testid="voice-preview"
              >
                <Icon name={playing === voice.id ? "pause" : "play"} small />
                {playing === voice.id ? "Playing" : "Hear"}
              </button>
            )}
          </div>
        );
      })}
      {problem && <p className="row-note err">{problem}</p>}
    </div>
  );
}

/** What ElevenLabs has counted this period, and what is left. */
function VoiceCredits({ usage, error }: { usage: VoiceUsage | null; error: Error | null }) {
  if (!usage) return <p className="fine">{error ? error.message : "Asking ElevenLabs…"}</p>;
  const share = usage.limit > 0 ? Math.min(1, usage.used / usage.limit) : 1;
  const resets = usage.resets_at
    ? new Date(usage.resets_at * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" })
    : null;
  return (
    <div className="vcredits" data-testid="voice-credits">
      <div className="vcredits-n">
        <b className="dotnum">{usage.used.toLocaleString("en-US")}</b>
        <span className="fine">
          of {usage.limit.toLocaleString("en-US")} characters used{usage.tier ? ` on ${usage.tier}` : ""}
          {resets ? `, resets ${resets}` : ""}. Speaking an answer costs one character a letter.
        </span>
      </div>
      <div className={`vcredits-bar${usage.left / Math.max(1, usage.limit) < 0.1 ? " low" : ""}`} aria-hidden="true">
        <i style={{ width: `${(share * 100).toFixed(1)}%` }} />
      </div>
    </div>
  );
}

/** Settings > Features: every part of Gary that can be switched on and off (lib/features.ts). */
function FeaturesSection({
  config,
  change,
  busy,
}: {
  config: ConfigState;
  change: (changes: Record<string, unknown>) => Promise<void>;
  busy: boolean;
}) {
  return (
    <Section
      id="features"
      title="Features"
      intro="Switch parts of Gary on and off."
    >
      <div className="feats">
        {FEATURES.map((feature) => {
          const on = feature.read(config);
          if (on === undefined) return null;
          const blocked = blockedBy(feature, config);
          const when = whenItApplies(feature);
          return (
            <div
              className={`feat${blocked ? " blocked" : ""}`}
              key={feature.id}
              data-testid={`feature-${feature.id}`}
              title={feature.detail}
            >
              <span className="feat-t">
                <b>{feature.name}</b>
                <span className="fine">
                  {blocked ? `Needs ${blocked.name}.` : feature.description}
                  {when && !blocked ? <em> · {when}</em> : null}
                </span>
              </span>
              {feature.section ? (
                <a
                  className="feat-go"
                  href={`#/settings/${feature.section}`}
                  data-testid="feature-settings"
                >
                  Settings
                  <Icon name="arrow" small />
                </a>
              ) : (
                <span />
              )}
              <Switch
                on={on && !blocked}
                disabled={Boolean(blocked) || busy}
                label={feature.name}
                onChange={(value) => void change(feature.patch(value))}
                testId="feature-switch"
              />
            </div>
          );
        })}
      </div>
    </Section>
  );
}

/** The Claude subscription through Claude Code's login: on or off, and whether it can work. */
function SubscriptionRow({
  providers,
  change,
}: {
  providers: NonNullable<ConfigState["providers"]>;
  change: (changes: Record<string, unknown>) => Promise<void>;
}) {
  const [asking, setAsking] = useState(false);
  const on = providers.subscription !== null;
  const set = async (value: boolean) => {
    await change({ claude_subscription: value });
    forgetModels();
    setAsking(false);
  };
  let hint: string;
  if (on && providers.claude_code_login) {
    hint = `On. Models under "${providers.subscription}" run on your Claude plan, signed in as Claude Code on this machine.`;
  } else if (on) {
    hint =
      "On, but Claude Code is not signed in on the machine Gary runs on. Run claude there and log in.";
  } else if (providers.claude_code_login) {
    hint =
      "Run Claude on your Claude plan with the Claude Code login on this machine, instead of an API key.";
  } else {
    hint =
      "Runs Claude on your Claude plan. Needs Claude Code signed in on the machine Gary runs on.";
  }
  return (
    <>
      <Row label="Use your Claude plan" hint={hint}>
        <Switch
          on={on || asking}
          label="Use your Claude plan"
          testId="subscription-switch"
          onChange={(value) =>
            value ? setAsking(true) : void set(false).catch(() => {})
          }
        />
      </Row>
      {asking && !on && (
        <div className="sub-warn" data-testid="subscription-warning">
          <p>
            Gary passes your Claude Code login on as if it came from Claude
            Code. Anthropic does not allow that, and it is your account at
            stake.
          </p>
          <div className="btns">
            <button
              {...part("button", "button-primary")} className="gen sm"
              onClick={() => void set(true).catch(() => setAsking(false))}
              data-testid="subscription-confirm"
            >
              Turn on anyway
            </button>
            <button {...part("button")} className="ab" onClick={() => setAsking(false)}>
              Cancel
            </button>
          </div>
        </div>
      )}
    </>
  );
}

/** A write-only secret: set or not set, a field to give a new one, and Remove. */
export function SecretRow({
  name,
  label,
  set,
  save,
}: {
  name: string;
  label: string;
  set: boolean;
  save: (name: string, value: string | null) => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState("");
  const [saving, setSaving] = useState(false);
  const submit = async () => {
    if (!value.trim()) return;
    setSaving(true);
    try {
      await save(name, value.trim());
      setValue("");
      setEditing(false);
    } catch {
      /* the page shows why */
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="seg-row secret" data-testid={`secret-${name}`}>
      <span>
        {label}
        <br />
        <span className={`fine ${set ? "set" : ""}`} data-testid="secret-state">
          {set ? "set" : "not set"}
        </span>
      </span>
      {editing ? (
        <form
          className="secret-form"
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          <input
            type="password"
            autoComplete="off"
            spellCheck={false}
            value={value}
            placeholder={set ? "A new value" : "Paste it here"}
            aria-label={label}
            onChange={(e) => setValue(e.target.value)}
            autoFocus
          />
          <button
            {...part("button", "button-primary")} className="gen sm"
            disabled={!value.trim() || saving}
            type="submit"
          >
            Save
          </button>
          <button
            {...part("button")} className="ab"
            type="button"
            onClick={() => setEditing(false)}
          >
            Cancel
          </button>
        </form>
      ) : (
        <div className="btns">
          <button
            {...part("button")} className="ab"
            onClick={() => setEditing(true)}
            data-testid="secret-edit"
          >
            <Icon name="key" small />
            {set ? "Replace" : "Set"}
          </button>
          {set && (
            <button
              {...part("button", "button-danger")} className="ab danger"
              onClick={() => void save(name, null)}
              data-testid="secret-remove"
            >
              Remove
            </button>
          )}
        </div>
      )}
    </div>
  );
}

const SWATCHES = [
  "#8f78f0",
  "#6cb6ff",
  "#5bd68a",
  "#e0c341",
  "#ff7a66",
  "#d96bd1",
  "#4fd1c5",
  "#b8a99a",
];

type AgentRow = NonNullable<ConfigState["agents"]>[number];

/** Settings > Agents: every agent with Quiff in its colour; add, edit and remove. */
function AgentsSection({
  config,
  change,
}: {
  config: ConfigState;
  change: (changes: Record<string, unknown>) => Promise<void>;
}) {
  const agents = config.agents ?? [];
  const { health } = useGary();
  const [editing, setEditing] = useState<AgentRow | "new" | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  return (
    <Section
      id="agents"
      title="Agents"
      intro="Several agents in one Gary, each with its own name, colour, model, instructions and memory bank. Pick one for a new chat."
    >
      {agents.map((agent) => (
        <div
          className="seg-row agent-row"
          key={agent.id}
          data-testid={`agent-${agent.id}`}
        >
          <span className="agent-opt">
            <span
              className="aav quiffy"
              style={{ "--agent": agent.colour } as React.CSSProperties}
            >
              <Quiff
                state="idle"
                size="compact"
                scale={2}
                still
                colour={agent.colour}
                title={agent.name}
              />
            </span>
            <span>
              <b>{agent.name}</b> <span className="fine mono">{agent.id}</span>
              <br />
              <span className="fine">
                {hasAuto(health.api) && (agent.auto ?? config.auto?.default) === true && agent.id !== "gary"
                  ? "Auto · "
                  : ""}
                {agent.model
                  ? modelLabel(agent.model)
                  : `${modelLabel(config.model)} (default)`}
                {agent.effort ? ` · ${agent.effort}` : ""}
                {agent.bank && agent.bank !== config.memory.bank
                  ? ` · bank ${agent.bank}`
                  : ""}
                {agent.prompt_text ? " · own instructions" : ""}
                {agentToolsNote(agent).short && (
                  <span title={agentToolsNote(agent).full} data-testid="agent-tools">
                    {` · ${agentToolsNote(agent).short}`}
                  </span>
                )}
              </span>
            </span>
          </span>
          <div className="btns">
            <button
              {...part("button")} className="ab"
              onClick={() => setEditing(agent)}
              data-testid="agent-edit"
            >
              <Icon name="pen" small />
              Edit
            </button>
            {agent.id !== "gary" &&
              (removing === agent.id ? (
                <>
                  <span className="fine">Its sessions stay.</span>
                  <button
                    {...part("button", "button-danger")} className="ab danger solid"
                    onClick={() => {
                      setRemoving(null);
                      void change({ agents: { [agent.id]: null } });
                    }}
                    data-testid="agent-remove-confirm"
                  >
                    Remove {agent.name}
                  </button>
                  <button {...part("button")} className="ab" onClick={() => setRemoving(null)}>
                    Cancel
                  </button>
                </>
              ) : (
                <button
                  {...part("button", "button-danger")} className="ab danger"
                  onClick={() => setRemoving(agent.id)}
                  data-testid="agent-remove"
                >
                  <Icon name="trash" small />
                </button>
              ))}
          </div>
        </div>
      ))}
      {editing ? (
        <AgentForm
          key={editing === "new" ? "new" : editing.id}
          agent={editing === "new" ? null : editing}
          taken={agents.map((a) => a.id)}
          defaults={config}
          onCancel={() => setEditing(null)}
          onSave={async (id, fields) => {
            await change({ agents: { [id]: fields } });
            setEditing(null);
          }}
        />
      ) : (
        <div className="btns" style={{ marginTop: 12 }}>
          <button
            {...part("button", "button-primary")} className="gen sm"
            onClick={() => setEditing("new")}
            data-testid="agent-add"
          >
            <Icon name="plus" small />
            Add an agent
          </button>
        </div>
      )}
    </Section>
  );
}

function slug(name: string): string {
  return name
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 32);
}

function AgentForm({
  agent,
  taken,
  defaults,
  onCancel,
  onSave,
}: {
  agent: AgentRow | null;
  taken: string[];
  defaults: ConfigState;
  onCancel: () => void;
  onSave: (id: string, fields: Record<string, unknown>) => Promise<void>;
}) {
  const gary = agent?.id === "gary";
  const [name, setName] = useState(agent?.name ?? "");
  const [colour, setColour] = useState(agent?.colour ?? SWATCHES[0]);
  const [model, setModel] = useState<string | null>(agent?.model ?? null);
  const { health } = useGary();
  const autoApi = hasAuto(health.api) && defaults.auto !== undefined;
  // true: this agent's new chats start in Auto; false: they do not; null: they follow the default
  const [auto, setAuto] = useState<boolean | null>(agent?.auto ?? null);
  const [effort, setEffort] = useState<string | null>(agent?.effort ?? null);
  const [bank, setBank] = useState(agent?.bank ?? "");
  const [prompt, setPrompt] = useState(agent?.prompt_text ?? "");
  // Auto is on for this agent: its own setting, else what new chats start in
  const agentAuto = autoApi && (auto ?? defaults.auto?.default === true);
  const id = agent?.id ?? slug(name);
  const clash = !agent && taken.includes(id);
  const valid =
    gary ||
    (name.trim() &&
      /^[a-z0-9][a-z0-9_-]{0,31}$/.test(id) &&
      /^#[0-9a-f]{6}$/i.test(colour) &&
      !clash);
  return (
    <form
      className="agent-form"
      data-testid="agent-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (!valid) return;
        const fields: Record<string, unknown> = gary
          ? { bank: bank.trim() || null, prompt_text: prompt }
          : {
              name: name.trim(),
              colour: colour.toLowerCase(),
              model,
              ...(autoApi ? { auto } : {}),
              effort,
              bank: bank.trim() || null,
              prompt_text: prompt,
            };
        void onSave(id, fields);
      }}
    >
      <h3 className="ssub">{agent ? `Edit ${agent.name}` : "A new agent"}</h3>
      {!gary && (
        <>
          <Row
            label="Name"
            hint={
              agent
                ? `id ${id}`
                : id
                  ? `id ${id}${clash ? " is taken" : ""}`
                  : "Shown on Home and in chats"
            }
          >
            <input
              className="finput"
              value={name}
              maxLength={40}
              onChange={(e) => setName(e.target.value)}
              aria-label="Agent name"
              data-testid="agent-name"
              autoFocus
            />
          </Row>
          <Row label="Colour" hint="Quiff wears it.">
            <div className="colours">
              {SWATCHES.map((c) => (
                <button
                  type="button"
                  key={c}
                  className={`swatch${c === colour.toLowerCase() ? " on" : ""}`}
                  style={{ background: c }}
                  aria-label={c}
                  onClick={() => setColour(c)}
                />
              ))}
              <input
                type="color"
                value={/^#[0-9a-f]{6}$/i.test(colour) ? colour : "#8f78f0"}
                onChange={(e) => setColour(e.target.value)}
                aria-label="Any colour"
                data-testid="agent-colour"
              />
              <span
                className="aav quiffy"
                style={{ "--agent": colour } as React.CSSProperties}
              >
                <Quiff
                  state="idle"
                  size="compact"
                  scale={2}
                  colour={colour}
                  title="Preview"
                />
              </span>
            </div>
          </Row>
          <Row
            label="Model"
            hint={
              model ? undefined : `The default, ${modelLabel(defaults.model)}`
            }
          >
            <div className="btns">
              <ModelPicker
                model={agentAuto ? AUTO : (model ?? defaults.model)}
                auto={autoApi}
                testId="agent-model-picker"
                onPick={(picked) => {
                  if (picked === AUTO) {
                    setAuto(true);
                    return;
                  }
                  setModel(picked);
                  setAuto(defaults.auto?.default ? false : null);
                }}
              />
              {(model || auto !== null) && (
                <button
                  type="button"
                  {...part("button")} className="ab"
                  onClick={() => {
                    setModel(null);
                    setAuto(null);
                  }}
                >
                  Use the default
                </button>
              )}
            </div>
          </Row>
          {agentAuto && (
            <Row
              label="Smart model"
              hint={
                defaults.auto?.smart
                  ? `Auto's smart model, ${modelLabel(defaults.auto.smart)} (Settings > Auto), is used before this.`
                  : "What Auto hands hard messages to for this agent."
              }
            >
              <ModelPicker
                model={model ?? defaults.model}
                testId="agent-smart-picker"
                onPick={setModel}
              />
            </Row>
          )}
          <Row label="Effort">
            <EffortPicker effort={effort} onPick={setEffort} />
          </Row>
        </>
      )}
      <Row
        label="Memory bank"
        hint={`Empty: the shared bank, ${defaults.memory.bank}.`}
      >
        <input
          className="finput"
          value={bank}
          placeholder={defaults.memory.bank}
          onChange={(e) => setBank(e.target.value)}
          aria-label="Memory bank"
          data-testid="agent-bank"
        />
      </Row>
      <div className="seg-row" style={{ display: "block" }}>
        <span>
          Instructions
          <br />
          <span className="fine">
            Added to the system prompt of this agent's new sessions. Kept as
            agents/{id || "id"}.md in Gary's home.
          </span>
        </span>
        <textarea
          className="finput prompt"
          rows={5}
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="You are Merlin. You plan, and you check before you act."
          aria-label="Instructions"
          data-testid="agent-prompt"
        />
      </div>
      <div className="btns" style={{ marginTop: 10 }}>
        <button
          {...part("button", "button-primary")} className="gen sm"
          type="submit"
          disabled={!valid}
          data-testid="agent-save"
        >
          Save
        </button>
        <button {...part("button")} className="ab" type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

const CHANNEL_INFO: Record<
  string,
  { title: string; token: string; tokenLabel: string; who: string }
> = {
  telegram: {
    title: "Telegram",
    token: "GARY_TELEGRAM_TOKEN",
    tokenLabel: "Bot token (from @BotFather)",
    who: "Your user id: send any message to @userinfobot in Telegram.",
  },
  discord: {
    title: "Discord",
    token: "GARY_DISCORD_TOKEN",
    tokenLabel: "Bot token (Developer Portal > Bot)",
    who: "Your user id: Settings > Advanced > Developer Mode on, then right-click yourself > Copy User ID. The bot answers DMs, and in servers when it is mentioned.",
  },
};

/** Settings > Channels: Telegram and Discord, each off until switched on. */
function ChannelsSection({
  config,
  change,
  secret,
  refresh,
}: {
  config: ConfigState;
  change: (changes: Record<string, unknown>) => Promise<void>;
  secret: (name: string, value: string | null) => Promise<void>;
  refresh: (update: (c: ConfigState | null) => ConfigState | null) => void;
}) {
  const { client } = useGary();
  const channels = config.channels ?? [];
  const connecting = channels.some((c) => c.running && !c.connected);
  // while a bot connects, ask again every few seconds so the page shows when it is in
  useEffect(() => {
    const timer = window.setInterval(
      () => {
        client.channels().then(
          ({ channels: fresh }) =>
            refresh((c) => (c ? { ...c, channels: fresh } : c)),
          () => {},
        );
      },
      connecting ? 2000 : 10000,
    );
    return () => window.clearInterval(timer);
  }, [client, connecting, refresh]);
  return (
    <Section
      id="channels"
      title="Channels"
      intro="Talk to Gary from Telegram or Discord."
      info="Only the user ids on a channel's allow-list get an answer; with an empty list nobody does."
    >
      {channels.map((channel) => (
        <ChannelCard
          key={channel.name}
          channel={channel}
          agents={config.agents ?? []}
          change={change}
          secret={secret}
        />
      ))}
    </Section>
  );
}

function ChannelCard({
  channel,
  agents,
  change,
  secret,
}: {
  channel: NonNullable<ConfigState["channels"]>[number];
  agents: NonNullable<ConfigState["agents"]>;
  change: (changes: Record<string, unknown>) => Promise<void>;
  secret: (name: string, value: string | null) => Promise<void>;
}) {
  const { client } = useGary();
  const info = CHANNEL_INFO[channel.name];
  const [allow, setAllow] = useState(channel.allow.join(", "));
  const [testing, setTesting] = useState<{ ok: boolean; text: string } | null>(
    null,
  );
  useEffect(() => setAllow(channel.allow.join(", ")), [channel.allow]);
  const status = !channel.enabled
    ? { cls: "idle", text: "off" }
    : !channel.token
      ? { cls: "wait", text: "needs a token" }
      : channel.connected
        ? {
            cls: "ok",
            text: `connected${channel.bot ? ` as ${channel.bot}` : ""}`,
          }
        : { cls: "run", text: "connecting" };
  const ids = allow
    .split(/[\s,]+/)
    .map((x) => x.trim())
    .filter(Boolean);
  const changed = ids.join(",") !== channel.allow.join(",");
  return (
    <div className="chan" data-testid={`channel-${channel.name}`}>
      <div className="seg-row">
        <span>
          <b>{info.title}</b>
          <br />
          <span className={`chip ${status.cls}`} data-testid="channel-status">
            {status.text}
          </span>
        </span>
        <Switch
          on={channel.enabled}
          label={`${info.title} on`}
          onChange={(on) =>
            void change({ channels: { [channel.name]: { enabled: on } } })
          }
          testId="channel-enabled"
        />
      </div>
      {!channel.enabled ? (
        <p className="fine chan-off" data-testid="channel-off">
          Off. Turn it on to set the bot token, who may talk to it and which
          agent answers.
        </p>
      ) : (
        <>
          {channel.last_error && (
            <p className="fine chan-err" data-testid="channel-error">
              Last error
              {channel.last_error_at
                ? ` (${new Date(channel.last_error_at * 1000).toLocaleTimeString()})`
                : ""}
              : {channel.last_error}
            </p>
          )}
          <SecretRow
            name={info.token}
            label={info.tokenLabel}
            set={channel.token}
            save={secret}
          />
          <Row label="Allowed user ids" hint={info.who}>
            <form
              className="secret-form"
              onSubmit={(e) => {
                e.preventDefault();
                void change({ channels: { [channel.name]: { allow: ids } } });
              }}
            >
              <input
                className="finput"
                value={allow}
                placeholder="123456789"
                onChange={(e) => setAllow(e.target.value)}
                aria-label={`${info.title} allowed user ids`}
                data-testid="channel-allow"
              />
              <button {...part("button", "button-primary")} className="gen sm" type="submit" disabled={!changed}>
                Save
              </button>
            </form>
          </Row>
          <Row label="Agent" hint="Who answers here.">
            <select
              className="finput"
              value={channel.agent}
              onChange={(e) =>
                void change({
                  channels: { [channel.name]: { agent: e.target.value } },
                })
              }
              aria-label={`${info.title} agent`}
              data-testid="channel-agent"
            >
              {agents.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          </Row>
          <div className="seg-row">
            <span className="fine">
              {testing ? (
                <span
                  className={testing.ok ? "set" : "bad"}
                  data-testid="channel-test-result"
                >
                  {testing.text}
                </span>
              ) : (
                "Sends a message to the first allowed user."
              )}
            </span>
            <button
              {...part("button")} className="ab"
              disabled={!channel.token || !channel.allow.length}
              onClick={async () => {
                setTesting(null);
                try {
                  const { sent_to } = await client.testChannel(channel.name);
                  setTesting({ ok: true, text: `Sent to ${sent_to}.` });
                } catch (error) {
                  setTesting({ ok: false, text: (error as Error).message });
                }
              }}
              data-testid="channel-test"
            >
              <Icon name="send" small />
              Send test message
            </button>
          </div>
        </>
      )}
    </div>
  );
}

function MemorySection({
  config,
  change,
  busy,
  secret,
}: {
  config: ConfigState;
  change: (changes: Record<string, unknown>) => Promise<void>;
  busy: boolean;
  secret: (name: string, value: string | null) => Promise<void>;
}) {
  const { client } = useGary();
  const memory = config.memory;
  const [bank, setBank] = useState(memory.bank);
  useEffect(() => setBank(memory.bank), [memory.bank]);
  const status = memory.running
    ? { cls: "ok", text: `on, bank ${memory.bank}` }
    : memory.enabled
      ? { cls: "wait", text: "on in the config, not running" }
      : { cls: "idle", text: "off" };
  return (
    <Section
      id="memory"
      title="Memory"
      intro="Gary recalls before it answers and keeps what was said."
      info="Changes here take effect when gary serve restarts. Turning memory off deletes nothing."
    >
      {!memory.enabled ? (
        <>
          <OffBar
            name="Memory"
            what="Turn it on to recall and save. Nothing in the bank was deleted."
            on={false}
            onChange={(on) => void change({ memory: { enabled: on } })}
            testId="memory-enabled"
          />
          {memory.running && (
            <Row label="Status">
              <span className="chip wait" data-testid="memory-running">
                still running until gary serve restarts
              </span>
            </Row>
          )}
        </>
      ) : (
        <>
          <Row label="Status">
            <span className={`chip ${status.cls}`} data-testid="memory-running">
              {status.text}
            </span>
          </Row>
          <Row label="Memory">
            <Switch
              on={memory.enabled}
              label="Memory on"
              onChange={(on) => void change({ memory: { enabled: on } })}
              testId="memory-enabled"
            />
          </Row>
          <Row
            label="Save every turn"
            hint="Each finished turn goes into memory by itself."
          >
            <Switch
              on={memory.auto_retain}
              label="Save every turn"
              onChange={(on) => void change({ memory: { auto_retain: on } })}
              testId="memory-auto"
            />
          </Row>
          <Row label="Bank" hint="Letters, digits, - and _.">
            <form
              className="secret-form"
              onSubmit={(e) => {
                e.preventDefault();
                if (bank.trim() && bank !== memory.bank)
                  void change({ memory: { bank: bank.trim() } });
              }}
            >
              <input
                value={bank}
                onChange={(e) => setBank(e.target.value)}
                aria-label="Memory bank"
                data-testid="memory-bank"
              />
              <button
                {...part("button", "button-primary")} className="gen sm"
                disabled={busy || !bank.trim() || bank === memory.bank}
                type="submit"
              >
                Save
              </button>
            </form>
          </Row>
          {memory.gate && (
            <RecallGateBlock
              gate={memory.gate}
              change={change}
              secret={secret}
              cacheId={cacheKey(client, "gate")}
              load={() => client.gate(50)}
              test={(message) => client.testGate(message)}
            />
          )}
        </>
      )}
    </Section>
  );
}

/** One line of the recall gate block: the name with its (i), then the control. */
function GateRow({ label, tip, children }: { label: string; tip: string; children: ReactNode }) {
  return (
    <div className="seg-row">
      <span>
        {label}
        <Info text={tip} />
      </span>
      {children}
    </div>
  );
}

/**
 * Settings > Memory > Recall gate: skip the memory search when a message doesn't need it.
 * One line per control, the rest in tooltips. `load` and `test` are the daemon's
 * /v1/memory/gate routes (passed in, so the block can be tried without a daemon).
 */
export function RecallGateBlock({
  gate,
  change,
  secret,
  cacheId,
  load,
  test,
}: {
  gate: GateSettings;
  change: (changes: Record<string, unknown>) => Promise<void>;
  secret: (name: string, value: string | null) => Promise<void>;
  /** Where the decisions are cached (null: not cached). */
  cacheId: string | null;
  load: () => Promise<{ gate: GateSettings; decisions: GateDecision[] }>;
  test: (message: string) => Promise<GateAnswer>;
}) {
  const set = (values: Record<string, unknown>) => change({ memory: { gate: values } });
  const missing = keyMissing(gate);
  const decisions = useCached(cacheId, load, [cacheId]);

  // the slider sends its value once it rests, and only when it was moved by hand
  const [threshold, setThreshold] = useState(sliderValue(gate.threshold));
  const moved = useRef(false);
  useEffect(() => {
    moved.current = false;
    setThreshold(sliderValue(gate.threshold));
  }, [gate.threshold]);
  useEffect(() => {
    if (!moved.current || threshold === gate.threshold) return;
    const timer = window.setTimeout(() => {
      moved.current = false;
      void set({ threshold });
    }, 450);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [threshold, gate.threshold]);

  const [advanced, setAdvanced] = useState({ url: gate.url, model: gate.model, timeout: String(gate.timeout_ms) });
  useEffect(
    () => setAdvanced({ url: gate.url, model: gate.model, timeout: String(gate.timeout_ms) }),
    [gate.url, gate.model, gate.timeout_ms],
  );
  const advancedChanged =
    advanced.url.trim() !== gate.url ||
    advanced.model.trim() !== gate.model ||
    advanced.timeout.trim() !== String(gate.timeout_ms);

  const [message, setMessage] = useState("");
  const [testing, setTesting] = useState(false);
  const [answer, setAnswer] = useState<GateAnswer | null>(null);
  const [testError, setTestError] = useState<string | null>(null);
  const runTest = async () => {
    if (!message.trim()) return;
    setTesting(true);
    setTestError(null);
    try {
      setAnswer(await test(message.trim()));
    } catch (error) {
      setAnswer(null);
      setTestError((error as Error).message);
    } finally {
      setTesting(false);
    }
  };
  const shown = answer ? verdict(answer) : null;
  const defaultUrl = gate.default_urls[gate.provider] ?? "";
  const defaultModel = gate.default_models[gate.provider] ?? "";
  const list = decisions.data?.decisions ?? null;

  return (
    <div className="rg" data-testid="recall-gate">
      <h3 className="ssub">
        Recall gate
        <Info text="Before the memory search on a later message, a small classifier scores whether the message needs memory at all. Below the threshold the search is skipped for that turn; Gary can still look things up with memory_recall. If the gate doesn't answer in time, memory is searched as usual." />
      </h3>
      {missing && (
        <div className="foff" data-testid="gate-key-missing">
          <span>
            <b>Add your Jev key to turn this on.</b>
          </span>
        </div>
      )}
      <GateRow label="Skip needless memory searches" tip="On: later messages that don't need memory answer without waiting for a search.">
        <Switch
          on={gate.enabled}
          label="Recall gate on"
          disabled={missing && !gate.enabled}
          onChange={(on) => void set({ enabled: on })}
          testId="gate-enabled"
        />
      </GateRow>
      <GateRow label="Provider" tip="Who scores the message. Jev was measured best on your own messages.">
        <div className="seg" role="radiogroup" aria-label="Gate provider" data-testid="gate-provider">
          {GATE_PROVIDERS.map((p) => (
            <button
              key={p.value}
              role="radio"
              aria-checked={gate.provider === p.value}
              onClick={() => gate.provider !== p.value && void set({ provider: p.value })}
              data-value={p.value}
            >
              {p.label}
            </button>
          ))}
        </div>
      </GateRow>
      <p className="fine rg-note" data-testid="gate-provider-note">
        {providerNote(gate.provider)}
      </p>
      {gate.provider !== "laya" && (
        <SecretRow name={gate.api_key_env} label={keyLabel(gate.provider)} set={gate.key_set} save={secret} />
      )}
      <GateRow
        label="Threshold"
        tip="Scores below this skip the search. Higher skips more, and risks skipping a message that needed memory. 0.30 skipped half of your follow-ups and none that needed memory."
      >
        <span className="rg-slide">
          <span className="fine">fewer skips ←</span>
          <input
            type="range"
            min={GATE_MIN}
            max={GATE_MAX}
            step={GATE_STEP}
            value={threshold}
            aria-label="Gate threshold"
            data-testid="gate-threshold"
            onChange={(e) => {
              moved.current = true;
              setThreshold(Number(e.target.value));
            }}
          />
          <span className="fine">→ more skips</span>
          <b className="mono" data-testid="gate-threshold-value">
            {threshold.toFixed(2)}
          </b>
        </span>
      </GateRow>
      <GateRow
        label="Also on a chat's first message"
        tip="First messages almost always need memory (64 of 70 of yours did), so this is best left off."
      >
        <Switch
          on={gate.first_message}
          label="Also on a chat's first message"
          onChange={(on) => void set({ first_message: on })}
          testId="gate-first"
        />
      </GateRow>
      <details className="rg-adv" data-testid="gate-advanced">
        <summary>Advanced</summary>
        <form
          className="rg-adv-form"
          onSubmit={(e) => {
            e.preventDefault();
            const timeout = Number(advanced.timeout);
            void set({
              url: advanced.url.trim(),
              model: advanced.model.trim(),
              ...(Number.isInteger(timeout) ? { timeout_ms: timeout } : {}),
            });
          }}
        >
          <label>
            <span>URL</span>
            <input
              className="finput"
              value={advanced.url}
              placeholder={defaultUrl || "https://…/v1/systemone"}
              onChange={(e) => setAdvanced({ ...advanced, url: e.target.value })}
              aria-label="Gate URL"
            />
          </label>
          <label>
            <span>Model</span>
            <input
              className="finput"
              value={advanced.model}
              placeholder={defaultModel}
              onChange={(e) => setAdvanced({ ...advanced, model: e.target.value })}
              aria-label="Gate model"
            />
          </label>
          <label title="The longest a turn waits for the gate. Later than this, memory is searched as usual.">
            <span>Timeout (ms)</span>
            <input
              className="finput rg-num"
              inputMode="numeric"
              value={advanced.timeout}
              onChange={(e) => setAdvanced({ ...advanced, timeout: e.target.value })}
              aria-label="Gate timeout in milliseconds"
            />
          </label>
          <button {...part("button", "button-primary")} className="gen sm" type="submit" disabled={!advancedChanged}>
            Save
          </button>
        </form>
      </details>
      <GateRow label="Test a message" tip="Asks the gate now with these settings, on or off. Not logged.">
        <form
          className="secret-form"
          onSubmit={(e) => {
            e.preventDefault();
            void runTest();
          }}
        >
          <input
            value={message}
            placeholder="ok do it"
            onChange={(e) => setMessage(e.target.value)}
            aria-label="A message to test"
            data-testid="gate-test-input"
          />
          <button {...part("button", "button-primary")} className="gen sm" type="submit" disabled={!message.trim() || testing} data-testid="gate-test">
            {testing ? <Spinner /> : "Test"}
          </button>
        </form>
      </GateRow>
      {(shown || testError) && (
        <p className="rg-verdict" data-testid="gate-verdict">
          <span className={`chip ${shown ? shown.tone : "err"}`}>{shown ? shown.text : testError}</span>
          {answer && <span className="fine"> {answer.ms} ms</span>}
        </p>
      )}
      <h3 className="ssub">
        Recent decisions
        <Info text="The last 50 later messages the gate scored. A wrong skip here means the threshold is too high. Click one to open its chat. Kept 30 days." />
      </h3>
      {list === null && !decisions.error && (
        <p className="fine">
          <Spinner /> Reading…
        </p>
      )}
      {decisions.error && !list && <p className="fine err">{decisions.error.message}</p>}
      {list && list.length === 0 && (
        <p className="fine" data-testid="gate-log-empty">
          No decisions yet. They appear after later messages in a chat.
        </p>
      )}
      {list && list.length > 0 && (
        <div className="rg-log" data-testid="gate-log">
          {list.map((entry) => (
            <GateLogRow key={entry.id} entry={entry} threshold={gate.threshold} />
          ))}
        </div>
      )}
    </div>
  );
}

function GateLogRow({ entry, threshold }: { entry: GateDecision; threshold: number }) {
  const chip = decisionChip(entry);
  const when = new Date(entry.ts * 1000);
  const body = (
    <>
      <span className="rg-when mono">
        {when.toLocaleDateString(undefined, { month: "short", day: "numeric" })}{" "}
        {when.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" })}
      </span>
      <span className="rg-text" title={entry.error ?? entry.excerpt}>
        {entry.excerpt}
      </span>
      <span className="rg-score" title={`score ${scoreText(entry.score)}, threshold ${threshold.toFixed(2)}`}>
        <span className="rg-bar">
          <i style={{ width: `${Math.round((entry.score ?? 0) * 100)}%` }} />
          <b style={{ left: `${Math.round(threshold * 100)}%` }} />
        </span>
        <span className="mono">{scoreText(entry.score)}</span>
      </span>
      <span className={`chip ${chip.tone}`}>{chip.text}</span>
    </>
  );
  return entry.session_id ? (
    <a className="rg-row" href={`#/chat/${entry.session_id}`} data-testid="gate-log-row" data-decision={entry.decision}>
      {body}
    </a>
  ) : (
    <div className="rg-row" data-testid="gate-log-row" data-decision={entry.decision}>
      {body}
    </div>
  );
}

/** Settings > Security: the trust check, payments, approvals and the terminal sandbox. */
function SecuritySection({
  config,
  change,
}: {
  config: ConfigState;
  change: (changes: Record<string, unknown>) => Promise<void>;
}) {
  const trust = config.trust!;
  const security = config.security;
  return (
    <>
      <Section
        id="security"
        title="Trust check"
        intro="Before an action with side effects, Gary checks that you asked for it."
        info="A second model with no tools reads only your own messages and the action, and must quote you. Gary verifies the quote in code. No quote, no run: Gary asks you instead, or, with nobody there, doesn't run it."
      >
        {!trust.enabled ? (
          <OffBar
            name="The trust check"
            what="Actions run on the approval rules alone. Turn it on to check them against your words."
            on={false}
            onChange={(on) => void change({ trust: { enabled: on } })}
            testId="trust-enabled"
          />
        ) : (
          <>
            <Row label="Trust check">
              <Switch
                on={trust.enabled}
                label="Trust check on"
                onChange={(on) => void change({ trust: { enabled: on } })}
                testId="trust-enabled"
              />
            </Row>
            <Row label="Checker model" hint={trust.model ? undefined : "The session's own model."}>
              <span className="srow-gap">
                <ModelPicker
                  model={trust.model || config.model}
                  label={trust.model ? undefined : "Same as the session"}
                  onPick={(model) => void change({ trust: { model } })}
                />
                {trust.model && (
                  <button
                    {...part("button")} className="ab sm"
                    onClick={() => void change({ trust: { model: "" } })}
                    data-testid="trust-model-reset"
                  >
                    Use the session's
                  </button>
                )}
              </span>
            </Row>
          </>
        )}
        <Row label="Payments" hint="Payments always need your yes, whatever you said before.">
          <span
            className="chip wait"
            title="This rule can't be turned off."
            data-testid="payment-locked"
          >
            <Icon name="lock" small />
            always ask
          </span>
        </Row>
        <Row label="Approval rules" hint="Dangerous commands, from Settings > Tools.">
          <span className="chip idle mono" data-testid="approval-mode">
            {trust.approval_mode}
          </span>
        </Row>
        <Row label="Decisions">
          <a {...part("button")} className="ab sm" href="#/settings/trust-log" data-testid="open-trust-log">
            Open the trust log
          </a>
        </Row>
      </Section>
      {security && <VaultSettings enabled={security.vault} change={change} />}
      {config.computer && <ComputerSettings config={config} change={change} />}
      {security && (
        <Section
          id="sandbox"
          title="Terminal sandbox"
          intro="Commands Gary runs can't read its keys, the Vault or its database, or change its config."
          info="Linux only, with Landlock. Every command and background process starts inside a ruleset that keeps Gary's own secrets out of reach. Your other files are not protected unless you add them to [security] protect."
        >
          {!security.sandbox_available ? (
            <p className="fine" data-testid="sandbox-unavailable">
              Not available on this machine: it needs Linux with Landlock. Commands run without it.
            </p>
          ) : (
            <Row
              label="Sandbox"
              hint={security.sandbox_active ? "On for every command." : "Off: commands can read Gary's secrets."}
            >
              <Switch
                on={security.sandbox}
                label="Terminal sandbox on"
                onChange={(on) => void change({ security: { sandbox: on } })}
                testId="sandbox-enabled"
              />
            </Row>
          )}
          {security.protect.length > 0 && (
            <Row label="Also protected">
              <span className="mono fine">{security.protect.join(", ")}</span>
            </Row>
          )}
        </Section>
      )}
    </>
  );
}

/** Settings > Security > Gary's computer: on or off, idle timeout, screen size, the network
 * rule (read only), and a link to the screen with the live view and Reset. */
function ComputerSettings({
  config,
  change,
}: {
  config: ConfigState;
  change: (changes: Record<string, unknown>) => Promise<void>;
}) {
  const computer = config.computer!;
  const [idle, setIdle] = useState(String(computer.idle_minutes));
  return (
    <Section
      id="computer"
      title="Gary's computer"
      intro="A browser of Gary's own in a Docker container, which you can watch and take over."
      info="It can reach the internet but not this machine, your network or NetBird. Steps that send, buy or change things go to the trust check; payments always ask. Changes apply after gary serve restarts."
    >
      {!computer.enabled ? (
        <OffBar
          name="Gary's computer"
          what={computer.docker ? "Gary can't browse on its own." : "It needs Docker on the machine that runs gary serve."}
          on={false}
          onChange={(on) => void change({ computer: { enabled: on } })}
          testId="computer-enabled"
        />
      ) : (
        <>
          <Row label="Computer">
            <span className="srow-gap">
              <Switch on label="Computer on" onChange={(on) => void change({ computer: { enabled: on } })} testId="computer-enabled" />
              <a {...part("button")} className="ab sm" href="#/computer">
                Open the live view
              </a>
            </span>
          </Row>
          <Row label="Stop when idle" hint="Minutes without a step.">
            <form
              className="secret-form"
              onSubmit={(e) => {
                e.preventDefault();
                const minutes = Number(idle);
                if (minutes >= 1) void change({ computer: { idle_minutes: Math.round(minutes) } });
              }}
            >
              <input value={idle} inputMode="numeric" onChange={(e) => setIdle(e.target.value)} aria-label="Idle minutes" />
              <button {...part("button", "button-primary")} className="gen sm" type="submit">
                Save
              </button>
            </form>
          </Row>
          <Row label="Screen">
            <span className="chip idle mono">
              {computer.width}x{computer.height}
            </span>
          </Row>
          <Row label="Network" hint="Blocked inside the box, by a firewall it can't change.">
            <span className="mono fine">host, LAN (10/8, 172.16/12, 192.168/16), NetBird 100.64/10, link-local, IPv6</span>
          </Row>
        </>
      )}
    </Section>
  );
}

/** Settings > Security > Vault: lock state, unlock mode, passphrase, lock now, export. */
function VaultSettings({
  enabled,
  change,
}: {
  enabled: boolean;
  change: (changes: Record<string, unknown>) => Promise<void>;
}) {
  const { client } = useGary();
  const [vault, setVault] = useState<VaultState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [form, setForm] = useState<"passphrase" | "mode" | "export" | null>(null);
  const [old, setOld] = useState("");
  const [next, setNext] = useState("");
  useEffect(() => {
    let live = true;
    client
      .vault()
      .then((v) => live && setVault(v))
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [client, enabled]);
  const done = (v?: VaultState) => {
    if (v) setVault(v);
    setForm(null);
    setOld("");
    setNext("");
  };
  const fail = (e: Error) => setError(e.message);
  return (
    <Section
      id="vault"
      title="Vault"
      intro="Logins, cards and secrets Gary uses without the model seeing them."
      info="Items are encrypted (AES-256-GCM) with a key that your passphrase unlocks. Showing a value always takes the passphrase. Auto-unlock keeps the key in a file only Gary can read, so jobs can sign in after a restart."
    >
      {!enabled ? (
        <OffBar
          name="The Vault"
          what="Gary can't sign in or use a secret. Nothing in it was deleted."
          on={false}
          onChange={(on) => void change({ security: { vault: on } })}
          testId="vault-enabled"
        />
      ) : !vault ? (
        error ? <p className="fine err">{error}</p> : <Spinner />
      ) : vault.state === "absent" ? (
        <Row label="Status">
          <a {...part("button")} className="ab sm" href="#/vault" data-testid="vault-open">
            Set it up on the Vault screen
          </a>
        </Row>
      ) : (
        <>
          <Row label="Status">
            <span className="srow-gap">
              <span className={`chip ${vault.state === "unlocked" ? "ok" : "wait"}`} data-testid="vault-settings-state">
                {vault.state}, {vault.items} items
              </span>
              {vault.state === "unlocked" && (
                <button {...part("button")} className="ab sm" onClick={() => void client.vaultPost("lock").then(done, fail)} data-testid="vault-settings-lock">
                  Lock now
                </button>
              )}
              <a {...part("button")} className="ab sm" href="#/vault">
                Open the Vault
              </a>
            </span>
          </Row>
          <Row
            label="Unlock"
            hint={
              vault.unlock === "auto"
                ? "Opens by itself after a restart."
                : vault.auto_unlock_offered
                  ? "Locked after every restart until you unlock it."
                  : "Locked after every restart. Auto-unlock needs the terminal sandbox (Linux)."
            }
          >
            <span className="srow-gap">
              <span className="chip idle mono">{vault.unlock}</span>
              {(vault.auto_unlock_offered || vault.unlock === "auto") && (
                <button {...part("button")} className="ab sm" onClick={() => setForm("mode")} data-testid="vault-mode">
                  {vault.unlock === "auto" ? "Use the passphrase" : "Unlock by itself"}
                </button>
              )}
            </span>
          </Row>
          <Row label="Passphrase">
            <span className="srow-gap">
              <button {...part("button")} className="ab sm" onClick={() => setForm("passphrase")} data-testid="vault-change-passphrase">
                Change
              </button>
              <button {...part("button")} className="ab sm" onClick={() => setForm("export")} data-testid="vault-export">
                Export, encrypted
              </button>
            </span>
          </Row>
          {form && (
            <form
              className="vbar"
              onSubmit={(e) => {
                e.preventDefault();
                setError(null);
                if (form === "passphrase") {
                  void client.vaultPost("passphrase", { old, new: next }).then((v) => {
                    done(v);
                    setNote("Passphrase changed.");
                  }, fail);
                } else if (form === "mode") {
                  const unlock = vault.unlock === "auto" ? "passphrase" : "auto";
                  void client.vaultPost("mode", { unlock, passphrase: old }).then(done, fail);
                } else {
                  void client
                    .vaultPost<Record<string, unknown>>("export", { passphrase: old })
                    .then((data) => {
                      const blob = new Blob([JSON.stringify(data)], { type: "application/json" });
                      return saveFile(blob, "gary-vault-export.json").then((where) => {
                        done();
                        setNote(
                          `Exported${where ? ` to ${where}` : ""}. The file only opens with your passphrase.`,
                        );
                      });
                    })
                    .catch(fail);
                }
              }}
            >
              <input
                type="password"
                value={old}
                autoFocus
                placeholder={form === "passphrase" ? "Current passphrase" : "Passphrase"}
                aria-label="Passphrase"
                onChange={(e) => setOld(e.target.value)}
              />
              {form === "passphrase" && (
                <input
                  type="password"
                  value={next}
                  placeholder="New passphrase"
                  aria-label="New passphrase"
                  onChange={(e) => setNext(e.target.value)}
                />
              )}
              <button {...part("button", "button-primary")} className="gen sm" type="submit" disabled={!old || (form === "passphrase" && next.length < 8)}>
                {form === "export" ? "Export" : "Save"}
              </button>
              <button {...part("button")} className="ab sm" type="button" onClick={() => done()}>
                Cancel
              </button>
            </form>
          )}
          {note && <p className="fine">{note}</p>}
          {error && <p className="fine err">{error}</p>}
        </>
      )}
    </Section>
  );
}

/** Settings > Trust log: every decision the trust check made, newest first. */
function TrustLogSection() {
  const { client } = useGary();
  const [entries, setEntries] = useState<TrustEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    client
      .trustLog({ limit: 200 })
      .then((answer) => live && setEntries(answer.entries))
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [client]);
  return (
    <Section
      id="trust-log"
      title="Trust log"
      intro="Every action the trust check looked at, and what it decided."
      info="Allowed actions show the words of yours that allowed them. Nothing here is sent anywhere."
    >
      {error && <p className="fine err">{error}</p>}
      {!entries && !error && (
        <p className="fine">
          <Spinner /> Reading the log…
        </p>
      )}
      {entries && entries.length === 0 && (
        <p className="fine" data-testid="trust-log-empty">
          No decisions yet. They appear here when Gary wants to send, change or delete something.
        </p>
      )}
      {entries && entries.length > 0 && (
        <div className="tlog" data-testid="trust-log">
          {entries.map((entry) => (
            <TrustLogRow key={entry.id} entry={entry} />
          ))}
        </div>
      )}
    </Section>
  );
}

function TrustLogRow({ entry }: { entry: TrustEntry }) {
  const tone =
    entry.decision === "allow"
      ? "ok"
      : entry.decision === "payment"
        ? "wait"
        : entry.outcome === "approved"
          ? "run"
          : "err";
  const label =
    entry.decision === "allow"
      ? "ran"
      : entry.decision === "payment"
        ? `payment, ${entry.outcome ?? "asked"}`
        : `asked, ${entry.outcome ?? "waiting"}`;
  const when = new Date(entry.ts * 1000);
  return (
    <div className="tlog-row" data-testid="trust-log-row" data-decision={entry.decision}>
      <span className={`chip ${tone}`}>{label}</span>
      <span className="tlog-what">
        <span className="mono">{entry.tool}</span> {entry.action}
        {entry.quotes.length > 0 && (
          <span className="tlog-why">
            Because you said: {entry.quotes.map((q) => `'${q.quote}'`).join(", ")}
          </span>
        )}
        {entry.decision !== "allow" && entry.reason && (
          <span className="tlog-why">{entry.reason}</span>
        )}
      </span>
      <span className="tlog-meta mono">
        {entry.session_id ? (
          <a href={`#/chat/${entry.session_id}`} title={entry.session_title}>
            {entry.session_title || entry.session_id.slice(0, 8)}
          </a>
        ) : (
          "deleted chat"
        )}
        <br />
        {when.toLocaleString()} {entry.ms !== null ? ` · ${entry.ms} ms` : ""}
      </span>
    </div>
  );
}

function LearningSection({
  config,
  change,
  busy,
}: {
  config: ConfigState;
  change: (changes: Record<string, unknown>) => Promise<void>;
  busy: boolean;
}) {
  const learning = config.learning;
  const [at, setAt] = useState(learning?.dream_at ?? "03:30");
  const [model, setModel] = useState(learning?.dream_model ?? "");
  useEffect(() => setAt(learning?.dream_at ?? "03:30"), [learning?.dream_at]);
  useEffect(
    () => setModel(learning?.dream_model ?? ""),
    [learning?.dream_model],
  );
  return (
    <Section
      id="learning"
      title="Learning"
      intro="Rules from your corrections, and a tidy-up every night."
      info="What Gary learns goes into the log on the Learning screen, where you can change or undo it. Nothing is announced."
    >
      {!learning ? (
        <p className="fine">
          This Gary is too old to learn. Update Gary and restart gary serve.
        </p>
      ) : (
        <>
          <Row
            label="Learn from corrections"
            hint="Keeps the rule when you correct Gary."
          >
            <Switch
              on={learning.live}
              label="Learn from corrections"
              onChange={(on) => void change({ learning: { live: on } })}
              testId="learning-live"
            />
          </Row>
          <Row
            label="Dream every night"
            hint="Looks over the day's sessions and tidies lessons, skills and memory."
          >
            <Switch
              on={learning.dream}
              label="Dream every night"
              onChange={(on) => void change({ learning: { dream: on } })}
              testId="learning-dream"
            />
          </Row>
          {learning.dream && (
            <>
              <Row
                label="Dream at"
                hint="Local time on the machine Gary runs on."
              >
                <form
                  className="secret-form"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (at !== learning.dream_at)
                      void change({ learning: { dream_at: at } });
                  }}
                >
                  <input
                    type="time"
                    value={at}
                    onChange={(e) => setAt(e.target.value)}
                    aria-label="Dream at"
                    data-testid="learning-dream-at"
                    disabled={!learning.dream}
                  />
                  <button
                    {...part("button", "button-primary")} className="gen sm"
                    disabled={busy || !at || at === learning.dream_at}
                    type="submit"
                  >
                    Save
                  </button>
                </form>
              </Row>
              <Row
                label="Dream model"
                hint="provider/model. Empty: each agent's own model."
              >
                <form
                  className="secret-form"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void change({
                      learning: { dream_model: model.trim() || null },
                    });
                  }}
                >
                  <input
                    value={model}
                    placeholder="the agent's own"
                    onChange={(e) => setModel(e.target.value)}
                    aria-label="Dream model"
                    data-testid="learning-dream-model"
                  />
                  <button
                    {...part("button", "button-primary")} className="gen sm"
                    disabled={
                      busy ||
                      (model.trim() || null) === (learning.dream_model ?? null)
                    }
                    type="submit"
                  >
                    Save
                  </button>
                </form>
              </Row>
            </>
          )}
        </>
      )}
    </Section>
  );
}

const APPROVAL: {
  value: ConfigState["approval"]["mode"];
  label: string;
  hint: string;
}[] = [
  { value: "ask", label: "Ask", hint: "Dangerous actions wait for your yes" },
  { value: "deny", label: "Refuse", hint: "Dangerous actions are never run" },
  { value: "allow", label: "Allow", hint: "Nothing asks in your chats, not even the trust check. Payments still ask." },
];

function ToolsSection({
  config,
  change,
}: {
  config: ConfigState;
  change: (changes: Record<string, unknown>) => Promise<void>;
}) {
  const mode = config.approval.mode;
  return (
    <Section
      id="tools"
      title="Tools"
      intro="Approval for dangerous actions, and MCP servers."
    >
      <Row
        label="Dangerous actions"
        hint={APPROVAL.find((a) => a.value === mode)?.hint}
      >
        <div
          className="seg"
          role="radiogroup"
          aria-label="Dangerous actions"
          data-testid="approval-mode"
        >
          {APPROVAL.map((a) => (
            <button
              key={a.value}
              role="radio"
              aria-checked={mode === a.value}
              data-value={a.value}
              onClick={() =>
                mode !== a.value && void change({ approval: { mode: a.value } })
              }
            >
              {a.label}
            </button>
          ))}
        </div>
      </Row>
      {config.review && <ReviewSettings config={config} change={change} />}
      <h3 className="ssub">
        MCP servers
        <Info text="Switching a server on or off takes effect when gary serve restarts." />
      </h3>
      {config.mcp_servers.length === 0 ? (
        <p className="fine">
          None in config.toml. Add them under [mcp_servers.name] with a url or a
          command.
        </p>
      ) : (
        <>
          {config.mcp_servers.map((server) => (
            <div
              className="seg-row mcp"
              key={server.name}
              data-testid={`mcp-${server.name}`}
            >
              <span>
                <b className="mono">{server.name}</b>
                <br />
                <span className="fine">
                  {server.transport === "http" ? "HTTP" : "stdio"}
                  {server.state === "up" ? ` · ${server.tools} tools` : ""}
                  {server.state === "down" && server.error
                    ? ` · ${server.error}`
                    : ""}
                </span>
              </span>
              <div className="btns">
                <span
                  className={`chip ${server.state === "up" ? "ok" : server.state === "down" ? "err" : "idle"}`}
                >
                  {server.state}
                </span>
                <Switch
                  on={server.enabled}
                  label={`${server.name} on`}
                  onChange={(on) =>
                    void change({
                      mcp_servers: { [server.name]: { enabled: on } },
                    })
                  }
                  testId={`mcp-toggle-${server.name}`}
                />
              </div>
            </div>
          ))}
        </>
      )}
    </Section>
  );
}

const ROUNDS = [1, 2, 3, 4, 5];

/** Review after build: on or off, how many reviews a turn gets at most, and the reviewer's
 * model. Settings > Features has the same switch. */
function ReviewSettings({
  config,
  change,
}: {
  config: ConfigState;
  change: (changes: Record<string, unknown>) => Promise<void>;
}) {
  const review = config.review!;
  return (
    <>
      <h3 className="ssub" id="review">
        Review after build
        <Info text="When a turn changed code in a git repo, a separate reviewer with a fresh context reads the diff. Gary fixes blocker and should findings in an automatic turn, then the reviewer looks again. Each round is extra model calls." />
      </h3>
      <Row label="Review after build" hint="A separate reviewer checks the diff, and Gary fixes what it finds.">
        <Switch
          on={review.enabled}
          label="Review after build on"
          onChange={(on) => void change({ review: { enabled: on } })}
          testId="review-enabled"
        />
      </Row>
      {review.enabled && (
        <>
          <Row label="Reviews per turn" hint="At most. A fix turn follows every review but the last.">
            <div className="seg" role="radiogroup" aria-label="Reviews per turn" data-testid="review-rounds">
              {ROUNDS.map((n) => (
                <button
                  key={n}
                  role="radio"
                  aria-checked={review.max_rounds === n}
                  data-value={n}
                  onClick={() => review.max_rounds !== n && void change({ review: { max_rounds: n } })}
                >
                  {n}
                </button>
              ))}
            </div>
          </Row>
          <Row label="Reviewer model" hint={review.model ? undefined : "The session's own model."}>
            <span className="srow-gap">
              <ModelPicker
                model={review.model || config.model}
                label={review.model ? undefined : "Same as the session"}
                onPick={(model) => void change({ review: { model } })}
              />
              {review.model && (
                <button
                  {...part("button")} className="ab sm"
                  onClick={() => void change({ review: { model: "" } })}
                  data-testid="review-model-reset"
                >
                  Use the session's
                </button>
              )}
            </span>
          </Row>
        </>
      )}
    </>
  );
}

function AppearanceSection() {
  const [toolsOpen, setToolsOpen] = usePref("toolsOpen");
  const { health, client } = useGary();
  const worn = useWorn();
  const themes = hasThemes(health.api);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  // the way back that no theme can style: Settings wears no theme stylesheet (lib/look.ts)
  const wearOwn = async () => {
    setBusy(true);
    setProblem(null);
    try {
      tookList(client, await client.useTheme(DEFAULT_ID));
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Section
      id="appearance"
      title="Appearance"
      intro="The theme is Gary's, the same in every app and browser. The rest is kept in this app or browser."
      info="A theme changes the colours, the fonts and the corners, and can change the layout too. Pick one on the Themes screen, or make your own. Ctrl Shift 0 wears Gary's own look in this window whatever the theme."
    >
      <div className="set-theme" data-testid="appearance-theme">
        <ThemePreview theme={worn.theme} name={worn.id === DEFAULT_ID ? OWN_LOOK : themeName(worn.theme.name)} small />
        <div className="set-theme-text">
          <b data-testid="appearance-theme-name">{worn.id === DEFAULT_ID ? OWN_LOOK : themeName(worn.theme.name)}</b>
          <span className="fine">
            {worn.id === DEFAULT_ID ? "built in" : `${worn.id} · by ${themeName(worn.theme.author)}`} · {worn.theme.scheme}
          </span>
          {themes ? (
            <a {...part("button")} className="ab sm" href="#/themes" data-testid="appearance-themes">
              <Icon name="themes" small /> Themes
            </a>
          ) : (
            <span className="fine">This Gary is too old for other themes.</span>
          )}
          {themes && worn.id !== DEFAULT_ID && !worn.previewing && (
            <button
              {...part("button")}
              className="ab sm"
              onClick={() => void wearOwn()}
              disabled={busy}
              data-testid="appearance-own"
            >
              <Icon name="shield" small /> Gary's own look
            </button>
          )}
          {problem && <span className="fine err">{problem}</span>}
        </div>
      </div>
      <MotionChoice />
      <BigMotionChoice />
      <Row
        label="Tool calls"
        hint={
          toolsOpen
            ? "Groups of calls start open"
            : "Groups of calls start folded to one line"
        }
      >
        <Switch
          on={toolsOpen}
          label="Open tool groups"
          onChange={setToolsOpen}
          testId="tools-open"
        />
      </Row>
    </Section>
  );
}

function ConnectionSections({
  onConnected,
  expires,
}: {
  onConnected?: (
    connection: Connection,
    health: Health,
    status: Status,
  ) => void;
  expires?: number;
}) {
  const { connection, health, status, disconnect, online } = useGary();
  const api = health.api ?? 1;
  const local = /^(127\.|localhost|\[::1\])/.test(hostOf(connection.url));
  return (
    <div id="set-connection">
      {WEB ? (
        <section {...part("card")} className="glass" data-testid="settings-connection">
          <h2>Signed in</h2>
          <p>
            This page is served by the Gary it shows.
            <Info text="The browser holds a session cookie, not the token, and the cookie ends when you sign out." />
          </p>
          <div className="kv">
            <span>Server</span>
            <b className="mono">{hostOf(connection.url)}</b>
          </div>
          {expires ? (
            <div className="kv">
              <span>Session ends</span>
              <b className="mono">
                {new Date(expires * 1000).toLocaleDateString()}
              </b>
            </div>
          ) : null}
          <div className="btns" style={{ marginTop: 14 }}>
            <button
              {...part("button", "button-danger")} className="ab danger"
              onClick={disconnect}
              data-testid="sign-out"
            >
              <Icon name="logout" small />
              Sign out
            </button>
          </div>
        </section>
      ) : (
        <section {...part("card")} className="glass" data-testid="settings-connection">
          <h2>Connection</h2>
          <p>
            Which gary serve this app talks to.
            <Info text="Saving checks the server and the token first." />
          </p>
          {onConnected && (
            <ConnectionForm
              initial={connection}
              onConnected={onConnected}
              submitLabel="Save"
            />
          )}
          {PairingCode && (
            <Suspense fallback={null}>
              <PairingCode connection={connection} />
            </Suspense>
          )}
          <div className="btns" style={{ marginTop: 14 }}>
            <button {...part("button", "button-danger")} className="ab danger" onClick={disconnect}>
              <Icon name="x" small />
              Forget the token
            </button>
          </div>
        </section>
      )}
      <section {...part("card")} className="glass" data-testid="settings-link">
        <h2>
          {WEB ? "How this page reaches Gary" : "How the app reaches Gary"}
        </h2>
        <div className="kv">
          <span>Server</span>
          <b className="mono">
            <i className={online ? "okd" : "errd"} /> {connection.url}
          </b>
        </div>
        <div className="kv">
          <span>Requests</span>
          <b>
            {WEB ? "same-origin fetch with a session cookie" : transportName()}
          </b>
        </div>
        <div className="kv">
          <span>API level</span>
          <b className="mono">
            {api} (the app needs {MIN_API}
            {api < MEMORY_EDIT_API
              ? `; editing memories needs ${MEMORY_EDIT_API}`
              : ""}
            )
          </b>
        </div>
        <div className="kv">
          <span>Memory</span>
          <b>
            {status
              ? status.memory
                ? "on"
                : "off in the server's config"
              : "–"}
          </b>
        </div>
        {WEB && !local && window.location.protocol === "http:" && (
          <p className="fine" style={{ marginTop: 10 }}>
            This page came over plain HTTP. Keep it on a trusted network or a
            VPN, or put a proxy with https in front of gary serve.
          </p>
        )}
        {!local && !WEB && (
          <p className="fine" style={{ marginTop: 10 }}>
            This is another machine. The token is the only lock and the traffic
            is plain HTTP, so keep it on a trusted network, a VPN or an SSH
            tunnel.
          </p>
        )}
      </section>
    </div>
  );
}

function KeysSection() {
  const mac = navigator.platform.toLowerCase().includes("mac");
  return (
    <section {...part("card")} className="glass" id="set-keys" data-testid="settings-keys">
      <h2>Keyboard shortcuts</h2>
      {KEYS.map(([what, key]) => (
        <div className="kv" key={what}>
          <span>{what}</span>
          <b>
            <kbd>{mac ? key.replace("Ctrl ", "⌘") : key}</kbd>
          </b>
        </div>
      ))}
    </section>
  );
}

function AboutSection() {
  const { health, status } = useGary();
  const updates = useUpdates();
  const api = health.api ?? 1;
  return (
    <section {...part("card")} className="glass" id="set-about" data-testid="settings-about">
      <h2>About</h2>
      <div className="kv">
        <span>App</span>
        <b className="mono">
          Gary {WEB ? "web" : "desktop"}{" "}
          {WEB ? APP_VERSION : (updates.version ?? APP_VERSION)}
        </b>
      </div>
      <div className="kv">
        <span>Server</span>
        <b className="mono">
          gary {health.version} · API {api}
        </b>
      </div>
      {status && (
        <div className="kv">
          <span>Daemon</span>
          <b className="mono">
            pid {status.pid} · Python {status.python}
            {status.rss_bytes
              ? ` · ${Math.round(status.rss_bytes / 1048576)} MB`
              : ""}
          </b>
        </div>
      )}
      <div className="kv">
        <span>Fonts</span>
        <b>Plus Jakarta Sans and Geist Mono, SIL Open Font License 1.1</b>
      </div>
    </section>
  );
}
