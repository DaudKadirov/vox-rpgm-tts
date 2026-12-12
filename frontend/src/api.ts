export interface VoiceOption {
  id: string;
  label: string;
  gender: "F" | "M";
  engine?: "silero" | "edge";
}

export interface CharacterProfile {
  display_name: string;
  voice: string;
  speed: number;
  pitch: string;
  muted?: boolean;
  auto_added?: boolean;
  gender_confident?: boolean;
}

export interface HistoryEntry {
  time: string;
  speaker: string;
  display_name: string;
  sprite: string;
  raw_input: string;
  spoken_text: string;
  voice: string;
  speed: number;
  pitch: string;
  muted: boolean;
}

export interface AppSettings {
  tts_engine?: "silero" | "edge";
  silero_version?: "v5" | "v4";
  tts_backend_url: string;
  strip_speaker_name: boolean;
  mute_narrator: boolean;
  auto_hook_games: boolean;
  clipboard_tts?: boolean;
  auto_translate: boolean;
  tts_volume: number;
  duck_bgm?: boolean;
  prefetch_count?: number;
  global_speed_mult: number;
}

export interface SpeakerState {
  game_title?: string;
  speaker: string;
  raw_speaker?: string;
  sprite?: string;
  face?: string;
  source?: string;
  updated_at?: number;
}

export interface AutoHookedGame {
  game_dir: string;
  time: string;
  status: string;
}

export interface RouterState {
  backend_ok: boolean;
  silero_status?: { installed: boolean; loaded: boolean; version?: string; error?: string | null };
  current_speaker: SpeakerState;
  settings: AppSettings;
  characters: Record<string, CharacterProfile>;
  history: HistoryEntry[];
  auto_hooked_games?: AutoHookedGame[];
  available_voices: VoiceOption[];
}

export interface GameEntry {
  path: string;
  name: string;
  engine: "MZ" | "MV" | "WOLF";
  hooked: boolean;
  has_backup: boolean;
}

declare global {
  interface Window {
    pywebview?: {
      api?: {
        pick_game_folder: () => Promise<string | null>;
      };
    };
  }
}

const API_BASE = "";

export function isFemaleVoice(voiceId: string, voices: VoiceOption[]): boolean {
  const found = voices.find((v) => v.id === voiceId);
  if (found) return found.gender === "F";
  return /Svetlana|Ava|Emma|Seraphina|Vivienne|baya|kseniya|xenia/i.test(voiceId);
}

export function parsePitch(pitch: string | undefined): number {
  const m = String(pitch || "0").match(/-?\d+/);
  return m ? parseInt(m[0], 10) : 0;
}

export function formatPitch(hz: number): string {
  const n = Math.round(hz);
  return `${n >= 0 ? "+" : ""}${n}Hz`;
}

export async function fetchState(): Promise<RouterState> {
  const r = await fetch(`${API_BASE}/api/state`);
  if (!r.ok) throw new Error("Router offline");
  return r.json();
}

export async function saveCharacter(key: string, profile: Partial<CharacterProfile>) {
  const r = await fetch(`${API_BASE}/api/character`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ key, ...profile }),
  });
  return r.json();
}

export async function quickFlipGender(key: string, gender: "F" | "M"): Promise<{ ok: boolean; character: CharacterProfile }> {
  const r = await fetch(`${API_BASE}/api/character/quick_gender`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ key, gender }),
  });
  return r.json();
}

export async function deleteCharacter(key: string) {
  await fetch(`${API_BASE}/api/character`, {
    method: "DELETE",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ key }),
  });
}

export async function saveSettings(settings: Partial<AppSettings>) {
  const r = await fetch(`${API_BASE}/api/settings`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(settings),
  });
  return r.json();
}

export async function testVoice(voice: string, speed: number, pitch: string, text: string): Promise<Blob> {
  const r = await fetch(`${API_BASE}/api/test`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ voice, speed, pitch, text }),
  });
  if (!r.ok) throw new Error("TTS failed");
  return r.blob();
}

export async function fetchGames(): Promise<GameEntry[]> {
  const r = await fetch(`${API_BASE}/api/games`);
  const data = await r.json();
  return data.games || [];
}

export async function toggleGameHook(path: string, action: "install" | "uninstall"): Promise<{ ok: boolean; games?: GameEntry[]; error?: string }> {
  const r = await fetch(`${API_BASE}/api/games/hook`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path, action }),
  });
  return r.json();
}
