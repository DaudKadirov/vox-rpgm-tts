import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  FolderPlus,
  Gamepad2,
  Mic,
  Play,
  RefreshCw,
  SlidersHorizontal,
  Trash2,
  Users,
  Volume2,
  VolumeX,
} from "lucide-react";

import { Button } from "./components/arc/button/button";
import { Badge } from "./components/arc/badge/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./components/arc/tabs/tabs";
import SegmentedControl from "./components/arc/segmented-control/segmented-control";
import { Slider } from "./components/arc/slider/slider";
import { Switch } from "./components/arc/switch/switch";
import { Select } from "./components/arc/select/select";
import { Input } from "./components/arc/input/input";
import { SearchField } from "./components/arc/search-field/search-field";
import { EmptyState } from "./components/arc/empty-state/empty-state";

import {
  deleteCharacter,
  fetchGames,
  fetchState,
  formatPitch,
  isFemaleVoice,
  parsePitch,
  quickFlipGender,
  saveCharacter,
  saveSettings,
  testVoice,
  toggleGameHook,
  type CharacterProfile,
  type GameEntry,
  type RouterState,
} from "./api";

const PITCH_PRESETS = [
  { value: "-14", label: "Бас" },
  { value: "-6", label: "Ниже" },
  { value: "0", label: "Ровный" },
  { value: "10", label: "Звонкий" },
  { value: "16", label: "Выше" },
];

function closestPitchPreset(hz: number): string {
  const nums = [-14, -6, 0, 10, 16];
  let best = nums[0];
  let minDiff = Math.abs(hz - best);
  for (const n of nums) {
    const d = Math.abs(hz - n);
    if (d < minDiff) {
      minDiff = d;
      best = n;
    }
  }
  return String(best);
}

export default function App() {
  const [state, setState] = useState<RouterState | null>(null);
  const [games, setGames] = useState<GameEntry[]>([]);
  const [activeTab, setActiveTab] = useState("live");
  const [selectedKey, setSelectedKey] = useState<string>("__NARRATOR__");
  const [search, setSearch] = useState("");
  const [castFilter, setCastFilter] = useState("all");
  const [toast, setToast] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  // Local draft for character editor so sliders feel instant
  const [draft, setDraft] = useState<{
    key: string;
    display_name: string;
    voice: string;
    speed: number;
    pitchHz: number;
    muted: boolean;
  } | null>(null);

  const audioRef = useRef<HTMLAudioElement | null>(null);
  const extAudioRef = useRef<HTMLAudioElement | null>(null);
  const extAudioCtxRef = useRef<AudioContext | null>(null);
  const toastTimer = useRef<number | null>(null);

  const notify = useCallback((msg: string) => {
    setToast(msg);
    if (toastTimer.current) window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(null), 2200);
  }, []);

  const playBlob = useCallback((blob: Blob, volume = 1.0, speed = 1.0) => {
    if (!audioRef.current) {
      audioRef.current = new Audio();
    }
    const audio = audioRef.current;
    audio.pause();
    const url = URL.createObjectURL(blob);
    audio.src = url;
    audio.volume = Math.max(0, Math.min(1, volume));
    audio.playbackRate = Math.max(0.5, Math.min(2.0, speed || 1.0));
    try {
      audio.preservesPitch = true;
    } catch {
      // ignore
    }
    audio.onended = () => URL.revokeObjectURL(url);
    audio.play().catch(() => {});
  }, []);

  const refresh = useCallback(async () => {
    try {
      const data = await fetchState();
      setState(data);
    } catch {
      // keep previous state if router is restarting
    }
  }, []);

  const refreshGames = useCallback(async () => {
    try {
      const list = await fetchGames();
      setGames(list);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    refresh();
    refreshGames();
    const id = window.setInterval(refresh, 1400);
    return () => window.clearInterval(id);
  }, [refresh, refreshGames]);

  // Real-time local audio playback stream for WOLF RPG Editor & universal clipboard games
  useEffect(() => {
    let es: EventSource | null = null;
    try {
      es = new EventSource("/api/playback/stream");
      es.onmessage = (evt) => {
        try {
          const data = JSON.parse(evt.data);
          if (data.stop) {
            if (extAudioRef.current) {
              extAudioRef.current.pause();
              extAudioRef.current.currentTime = 0;
            }
            return;
          }
          if (!data.seq) return;
          if (extAudioRef.current) {
            try {
              extAudioRef.current.pause();
              extAudioRef.current.currentTime = 0;
            } catch {
              // ignore
            }
          }
          const audio = new Audio(`/api/playback/audio/${data.seq}`);
          extAudioRef.current = audio;
          const speed = Math.max(0.5, Math.min(2.0, Number(data.speed) || 1.0));
          const gainVal = Math.max(0, Math.min(3.0, Number(data.gain) || 1.0));
          audio.playbackRate = speed;
          try {
            (audio as HTMLAudioElement & { preservesPitch?: boolean; webkitPreservesPitch?: boolean }).preservesPitch = true;
            (audio as HTMLAudioElement & { webkitPreservesPitch?: boolean }).webkitPreservesPitch = true;
          } catch {
            // ignore
          }
          if (gainVal > 1.01) {
            try {
              const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
              if (!extAudioCtxRef.current && Ctx) extAudioCtxRef.current = new Ctx();
              const ctx = extAudioCtxRef.current;
              if (ctx) {
                if (ctx.state === "suspended") ctx.resume().catch(() => {});
                const src = ctx.createMediaElementSource(audio);
                const gain = ctx.createGain();
                gain.gain.value = Math.min(3.0, gainVal);
                src.connect(gain);
                gain.connect(ctx.destination);
                audio.volume = 1.0;
              } else {
                audio.volume = 1.0;
              }
            } catch {
              audio.volume = 1.0;
            }
          } else {
            audio.volume = Math.max(0, Math.min(1, gainVal));
          }
          audio.play().catch(() => {
            fetch(`/api/playback/fallback/${data.seq}`, { method: "POST" }).catch(() => {});
          });
          refresh();
        } catch {
          // ignore malformed event
        }
      };
    } catch {
      // EventSource unavailable
    }
    return () => {
      if (es) es.close();
      if (extAudioRef.current) {
        try {
          extAudioRef.current.pause();
        } catch {
          // ignore
        }
      }
    };
  }, [refresh]);

  // Sync draft when selectedKey changes
  useEffect(() => {
    if (!state) return;
    const ch = state.characters[selectedKey];
    if (!ch) {
      const firstKey = Object.keys(state.characters)[0];
      if (firstKey && firstKey !== selectedKey) setSelectedKey(firstKey);
      return;
    }
    if (!draft || draft.key !== selectedKey) {
      setDraft({
        key: selectedKey,
        display_name: ch.display_name || selectedKey,
        voice: ch.voice,
        speed: ch.speed ?? 1.0,
        pitchHz: parsePitch(ch.pitch),
        muted: !!ch.muted,
      });
    }
  }, [state, selectedKey, draft]);

  const voices = state?.available_voices || [];
  const characters = state?.characters || {};
  const settings = state?.settings;

  // Determine active/most recent speaker for the Hero Live card
  const latestHistory = state?.history?.[0] || null;
  const activeSpeakerKey =
    (state?.current_speaker?.updated_at && state.current_speaker.speaker) ||
    latestHistory?.speaker ||
    "__NARRATOR__";
  const activeProfile: CharacterProfile | undefined = characters[activeSpeakerKey];
  const activeIsFemale = activeProfile ? isFemaleVoice(activeProfile.voice, voices) : false;

  const handleQuickGender = async (key: string, gender: "F" | "M", sampleText?: string) => {
    setBusyKey(key);
    try {
      const res = await quickFlipGender(key, gender);
      if (res.ok && res.character) {
        await refresh();
        if (draft && draft.key === key) {
          setDraft({
            key,
            display_name: res.character.display_name || key,
            voice: res.character.voice,
            speed: res.character.speed,
            pitchHz: parsePitch(res.character.pitch),
            muted: !!res.character.muted,
          });
        }
        notify(`${res.character.display_name || key}: ${gender === "F" ? "Женский голос" : "Мужской голос"}`);
        const previewText =
          sampleText && sampleText.trim().length > 2
            ? sampleText
            : `Привет! Теперь я говорю ${gender === "F" ? "женским" : "мужским"} голосом.`;
        const blob = await testVoice(
          res.character.voice,
          res.character.speed,
          res.character.pitch,
          previewText
        );
        playBlob(
          blob,
          settings?.tts_engine === "edge" ? Math.min(1, settings?.tts_volume ?? 1.0) : 1.0,
          settings?.tts_engine === "edge" ? 1.0 : res.character.speed * (settings?.global_speed_mult ?? 1.0)
        );
      }
    } catch {
      notify("Ошибка смены голоса");
    } finally {
      setBusyKey(null);
    }
  };

  const handleQuickPitch = async (key: string, hzStr: string) => {
    const ch = characters[key];
    if (!ch) return;
    const pitch = formatPitch(parseInt(hzStr, 10));
    await saveCharacter(key, { ...ch, pitch });
    await refresh();
    if (draft && draft.key === key) {
      setDraft({ ...draft, pitchHz: parseInt(hzStr, 10) });
    }
    notify(`Тон обновлён: ${pitch}`);
  };

  const handlePreview = async (voice: string, speed: number, pitch: string, text: string, keyTag?: string) => {
    setBusyKey(keyTag || "preview");
    try {
      const blob = await testVoice(voice, speed, pitch, text);
      if (blob.size < 100) {
        notify("Нет озвучиваемого текста");
        return;
      }
      playBlob(
        blob,
        settings?.tts_engine === "edge" ? Math.min(1, settings?.tts_volume ?? 1.0) : 1.0,
        settings?.tts_engine === "edge" ? 1.0 : speed * (settings?.global_speed_mult ?? 1.0)
      );
    } catch {
      notify("Не удалось озвучить — проверь движок");
    } finally {
      setBusyKey(null);
    }
  };

  const commitDraft = async (next: NonNullable<typeof draft>) => {
    setDraft(next);
    await saveCharacter(next.key, {
      display_name: next.display_name,
      voice: next.voice,
      speed: next.speed,
      pitch: formatPitch(next.pitchHz),
      muted: next.muted,
    });
    await refresh();
  };

  const handlePickGameFolder = async () => {
    let picked: string | null = null;
    if (window.pywebview?.api?.pick_game_folder) {
      picked = await window.pywebview.api.pick_game_folder();
    } else {
      picked = window.prompt("Вставь путь к папке RPG Maker MV/MZ игры:");
    }
    if (!picked) return;
    const res = await toggleGameHook(picked, "install");
    if (res.ok) {
      if (res.games) setGames(res.games);
      notify("Игра подключена к озвучке");
    } else {
      notify(res.error || "Не найдена папка RPG Maker MV/MZ");
    }
  };

  const filteredCast = useMemo(() => {
    const q = search.trim().toLowerCase();
    return Object.entries(characters)
      .filter(([key, ch]) => {
        if (q) {
          const hay = `${key} ${ch.display_name || ""}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        const fem = isFemaleVoice(ch.voice, voices);
        if (castFilter === "auto") return !!ch.auto_added;
        if (castFilter === "female") return fem;
        if (castFilter === "male") return !fem;
        if (castFilter === "muted") return !!ch.muted;
        return true;
      })
      .sort(([a], [b]) => {
        if (a === "__NARRATOR__") return -1;
        if (b === "__NARRATOR__") return 1;
        return a.localeCompare(b);
      });
  }, [characters, search, castFilter, voices]);

  const voiceSelectOptions = useMemo(
    () => voices.map((v) => ({ value: v.id, label: v.label })),
    [voices]
  );

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">VX</div>
          <div>
            <div className="brand-title">VOX Studio</div>
            <div className="brand-sub">RPG Maker MV/MZ • WOLF RPG • Автоозвучка по персонажам</div>
          </div>
        </div>

        <div className="status-row">
          {state?.current_speaker?.game_title && (
            <div className="status-pill">
              <Gamepad2 size={13} />
              <span>{state.current_speaker.game_title}</span>
            </div>
          )}
          <div className="status-pill">
            <span className={`pulse-dot ${state?.backend_ok ? "online" : ""}`} />
            <span>
              {settings?.tts_engine === "edge"
                ? state?.backend_ok
                  ? "Edge TTS • Облако"
                  : "Edge TTS • Офлайн"
                : state?.backend_ok
                  ? `Silero ${state?.silero_status?.version || "v5"} • Локально`
                  : `Silero ${state?.silero_status?.version || "v5"} • Загрузка...`}
            </span>
          </div>
        </div>
      </header>

      <main className="main-container">
        <Tabs value={activeTab} onValueChange={setActiveTab}>
          <TabsList>
            <TabsTrigger value="live">
              <Mic size={14} style={{ marginRight: 6 }} />
              Эфир
            </TabsTrigger>
            <TabsTrigger value="cast">
              <Users size={14} style={{ marginRight: 6 }} />
              Персонажи ({Object.keys(characters).length})
            </TabsTrigger>
            <TabsTrigger value="games">
              <Gamepad2 size={14} style={{ marginRight: 6 }} />
              Игры ({games.filter((g) => g.hooked).length}/{games.length})
            </TabsTrigger>
            <TabsTrigger value="settings">
              <SlidersHorizontal size={14} style={{ marginRight: 6 }} />
              Настройки
            </TabsTrigger>
          </TabsList>

          {/* ==================== TAB 1: LIVE ==================== */}
          <TabsContent value="live">
            <div className="section-stack" style={{ marginTop: 16 }}>
              {state?.auto_hooked_games && state.auto_hooked_games.length > 0 && (
                <div
                  className="hero-card"
                  style={{
                    padding: "12px 16px",
                    gap: 4,
                    borderColor: "rgba(250,250,250,0.32)",
                    background: "rgba(250,250,250,0.04)",
                  }}
                >
                  <div style={{ fontSize: 13.5, fontWeight: 600, color: "#FAFAFA" }}>
                    Новая игра подключена на лету — перезапусти её 1 раз
                  </div>
                  <div style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
                    Плагин установлен в{" "}
                    <strong style={{ color: "#E4E4E7", fontWeight: 500 }}>
                      {state.auto_hooked_games[0].game_dir.split(/[\\/]/).pop()}
                    </strong>{" "}
                    ({state.auto_hooked_games[0].time}). Закрой и открой игру заново, чтобы RPG Maker подхватил озвучку.
                  </div>
                </div>
              )}

              {settings && (
                <div className="hero-card" style={{ padding: "14px 18px", gap: 10 }}>
                  <Slider
                    label="Громкость озвучки (усиление до 300%)"
                    min={0}
                    max={3}
                    step={0.1}
                    value={settings.tts_volume ?? 1.8}
                    showValue
                    format={(v) => `${Math.round(v * 100)}%`}
                    marks={[
                      { value: 1, label: "100%" },
                      { value: 2, label: "200%" },
                      { value: 3, label: "300%" },
                    ]}
                    onValueChange={(v) =>
                      setState((prev) =>
                        prev ? { ...prev, settings: { ...prev.settings, tts_volume: v } } : prev
                      )
                    }
                    onValueCommit={async (v) => {
                      await saveSettings({ tts_volume: v });
                      notify(`Громкость озвучки: ${Math.round(v * 100)}%`);
                    }}
                  />
                </div>
              )}

              <div className="hero-card">
                <div className="hero-top">
                  <div>
                    <div className="eyebrow">Сейчас говорит</div>
                    <div className="speaker-name">
                      <span>{activeProfile?.display_name || activeSpeakerKey}</span>
                      <Badge tone="neutral" size="sm">
                        {activeIsFemale ? "Женский" : "Мужской"}
                      </Badge>
                      {activeProfile?.auto_added && (
                        <Badge tone="neutral" outline size="sm">
                          авто
                        </Badge>
                      )}
                    </div>
                  </div>

                  <div className="control-group">
                    <SegmentedControl
                      label="Пол персонажа"
                      value={activeIsFemale ? "F" : "M"}
                      onValueChange={(val) =>
                        handleQuickGender(
                          activeSpeakerKey,
                          val as "F" | "M",
                          latestHistory?.speaker === activeSpeakerKey ? latestHistory.spoken_text : undefined
                        )
                      }
                      options={[
                        { value: "F", label: "Женский" },
                        { value: "M", label: "Мужской" },
                      ]}
                    />
                  </div>
                </div>

                <div className="quote-box">
                  {latestHistory?.spoken_text ? (
                    <>
                      <div>«{latestHistory.spoken_text}»</div>
                      <div className="quote-meta">
                        <span>{latestHistory.voice}</span>
                        <span>Тон {latestHistory.pitch}</span>
                        <span>Скорость x{latestHistory.speed}</span>
                        <span>{latestHistory.time}</span>
                      </div>
                    </>
                  ) : (
                    <div style={{ color: "var(--text-muted)" }}>
                      Открой диалог в игре — здесь появится реплика, и ты сможешь в 1 клик поменять пол или тембр, если алгоритм ошибся.
                    </div>
                  )}
                </div>

                {activeProfile && (
                  <div className="quick-controls">
                    <div className="control-group">
                      <span className="control-label">Тембр:</span>
                      <SegmentedControl
                        label="Быстрый тон"
                        value={closestPitchPreset(parsePitch(activeProfile.pitch))}
                        onValueChange={(val) => handleQuickPitch(activeSpeakerKey, val)}
                        options={PITCH_PRESETS}
                      />
                    </div>

                    <div className="control-group">
                      <Button
                        variant="secondary"
                        size="sm"
                        loading={busyKey === activeSpeakerKey}
                        onClick={() =>
                          handlePreview(
                            activeProfile.voice,
                            activeProfile.speed,
                            activeProfile.pitch,
                            latestHistory?.spoken_text || `Привет! Это голос персонажа ${activeProfile.display_name}.`,
                            activeSpeakerKey
                          )
                        }
                      >
                        <Play size={13} />
                        Прослушать
                      </Button>

                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={async () => {
                          await saveCharacter(activeSpeakerKey, {
                            ...activeProfile,
                            muted: !activeProfile.muted,
                          });
                          await refresh();
                          notify(activeProfile.muted ? "Звук включён" : "Персонаж заглушён");
                        }}
                      >
                        {activeProfile.muted ? <VolumeX size={14} /> : <Volume2 size={14} />}
                        {activeProfile.muted ? "Вкл. звук" : "Мут"}
                      </Button>

                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setSelectedKey(activeSpeakerKey);
                          setDraft(null);
                          setActiveTab("cast");
                        }}
                      >
                        Тонкая настройка
                      </Button>
                    </div>
                  </div>
                )}
              </div>

              <div>
                <div className="eyebrow" style={{ marginBottom: 10 }}>
                  Лента реплик (исправляй пол любого персонажа прямо отсюда)
                </div>

                {!state?.history?.length ? (
                  <EmptyState
                    icon={<Mic size={22} />}
                    title="Реплик пока нет"
                    description="Запусти любую подключённую игру RPG Maker MV/MZ или WOLF RPG Editor и начни диалог — озвучка начнётся автоматически."
                  />
                ) : (
                  <div className="feed-list">
                    {state.history.slice(0, 25).map((item, idx) => {
                      const ch = characters[item.speaker];
                      const fem = isFemaleVoice(ch?.voice || item.voice, voices);
                      return (
                        <div className="feed-row" key={`${item.time}-${item.speaker}-${idx}`}>
                          <div className="feed-body">
                            <div className="feed-header">
                              <span className="feed-speaker">{ch?.display_name || item.display_name}</span>
                              <span className="feed-time">{item.time}</span>
                              {ch?.auto_added && (
                                <Badge tone="neutral" outline size="sm">
                                  авто
                                </Badge>
                              )}
                            </div>
                            <div className="feed-text">
                              {item.muted ? (
                                <span style={{ color: "var(--text-muted)" }}>[без озвучки]</span>
                              ) : (
                                item.spoken_text
                              )}
                            </div>
                            <div className="feed-voice">
                              {ch?.voice || item.voice} • {ch?.pitch || item.pitch} • x{ch?.speed || item.speed}
                            </div>
                          </div>

                          <div className="feed-actions">
                            <div className="gender-mini" title="Мгновенно сменить пол">
                              <button
                                type="button"
                                className={fem ? "active" : ""}
                                onClick={() => handleQuickGender(item.speaker, "F", item.spoken_text)}
                              >
                                Ж
                              </button>
                              <button
                                type="button"
                                className={!fem ? "active" : ""}
                                onClick={() => handleQuickGender(item.speaker, "M", item.spoken_text)}
                              >
                                М
                              </button>
                            </div>

                            {item.spoken_text && (
                              <Button
                                variant="ghost"
                                size="sm"
                                title="Повторить фразу текущим голосом"
                                onClick={() =>
                                  handlePreview(
                                    ch?.voice || item.voice,
                                    ch?.speed || item.speed,
                                    ch?.pitch || item.pitch,
                                    item.spoken_text,
                                    `hist-${idx}`
                                  )
                                }
                              >
                                <Play size={13} />
                              </Button>
                            )}

                            <Button
                              variant="ghost"
                              size="sm"
                              title="Открыть в редакторе персонажей"
                              onClick={() => {
                                setSelectedKey(item.speaker);
                                setDraft(null);
                                setActiveTab("cast");
                              }}
                            >
                              <SlidersHorizontal size={13} />
                            </Button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
          </TabsContent>

          {/* ==================== TAB 2: CAST ==================== */}
          <TabsContent value="cast">
            <div className="section-stack" style={{ marginTop: 16 }}>
              <div className="toolbar">
                <div style={{ flex: 1, minWidth: 220 }}>
                  <SearchField
                    label="Поиск персонажа"
                    placeholder="Имя на русском или японском..."
                    value={search}
                    onValueChange={setSearch}
                  />
                </div>
                <SegmentedControl
                  label="Фильтр персонажей"
                  value={castFilter}
                  onValueChange={setCastFilter}
                  options={[
                    { value: "all", label: "Все" },
                    { value: "auto", label: "Авто" },
                    { value: "female", label: "Жен." },
                    { value: "male", label: "Муж." },
                    { value: "muted", label: "Мут" },
                  ]}
                />
              </div>

              <div className="cast-layout">
                <div className="cast-list">
                  {filteredCast.map(([key, ch]) => {
                    const fem = isFemaleVoice(ch.voice, voices);
                    return (
                      <button
                        type="button"
                        key={key}
                        className={`cast-item ${selectedKey === key ? "selected" : ""}`}
                        onClick={() => {
                          setSelectedKey(key);
                          setDraft({
                            key,
                            display_name: ch.display_name || key,
                            voice: ch.voice,
                            speed: ch.speed ?? 1.0,
                            pitchHz: parsePitch(ch.pitch),
                            muted: !!ch.muted,
                          });
                        }}
                      >
                        <div style={{ minWidth: 0 }}>
                          <div className="cast-item-title">{ch.display_name || key}</div>
                          <div className="cast-item-sub">
                            {key} • {ch.pitch}
                          </div>
                        </div>
                        <div style={{ display: "flex", gap: 4, flexShrink: 0 }}>
                          {ch.muted && (
                            <Badge tone="neutral" outline size="sm">
                              мут
                            </Badge>
                          )}
                          <Badge tone="neutral" size="sm">
                            {fem ? "Ж" : "М"}
                          </Badge>
                        </div>
                      </button>
                    );
                  })}
                </div>

                {draft ? (
                  <div className="editor-panel">
                    <div className="hero-top">
                      <div>
                        <div className="eyebrow">Ключ в игре: {draft.key}</div>
                        <div className="speaker-name" style={{ fontSize: 19 }}>
                          {draft.display_name}
                        </div>
                      </div>
                      <SegmentedControl
                        label="Быстрый пол"
                        value={isFemaleVoice(draft.voice, voices) ? "F" : "M"}
                        onValueChange={(val) => handleQuickGender(draft.key, val as "F" | "M")}
                        options={[
                          { value: "F", label: "Женский" },
                          { value: "M", label: "Мужской" },
                        ]}
                      />
                    </div>

                    <div className="editor-grid">
                      <Input
                        label="Отображаемое имя"
                        value={draft.display_name}
                        onChange={(e) => setDraft({ ...draft, display_name: e.target.value })}
                        onBlur={() => {
                          commitDraft(draft);
                          notify("Имя сохранено");
                        }}
                      />

                      <Select
                        label="Голос движка"
                        value={draft.voice}
                        options={voiceSelectOptions}
                        onValueChange={(voice) => {
                          commitDraft({ ...draft, voice });
                          notify("Голос обновлён");
                        }}
                      />
                    </div>

                    <Slider
                      label="Высота тона (Pitch)"
                      min={-24}
                      max={24}
                      step={2}
                      value={draft.pitchHz}
                      showValue
                      format={(v) => `${v >= 0 ? "+" : ""}${v} Гц`}
                      marks={[
                        { value: -16, label: "Бас" },
                        { value: 0, label: "Норма" },
                        { value: 16, label: "Высокий" },
                      ]}
                      onValueChange={(v) => setDraft({ ...draft, pitchHz: v })}
                      onValueCommit={(v) => {
                        commitDraft({ ...draft, pitchHz: v });
                        notify(`Тон: ${formatPitch(v)}`);
                      }}
                    />

                    <Slider
                      label="Скорость речи"
                      min={0.7}
                      max={1.5}
                      step={0.02}
                      value={draft.speed}
                      showValue
                      format={(v) => `x${v.toFixed(2)}`}
                      onValueChange={(v) => setDraft({ ...draft, speed: v })}
                      onValueCommit={(v) => {
                        commitDraft({ ...draft, speed: v });
                        notify(`Скорость: x${v.toFixed(2)}`);
                      }}
                    />

                    <div className="switch-row">
                      <div className="switch-info">
                        <strong>Заглушить этого персонажа</strong>
                        <span>Его реплики не будут озвучиваться в игре</span>
                      </div>
                      <Switch
                        checked={draft.muted}
                        onCheckedChange={(checked) => {
                          commitDraft({ ...draft, muted: checked });
                          notify(checked ? "Персонаж заглушён" : "Озвучка включена");
                        }}
                      />
                    </div>

                    <div className="toolbar">
                      <Button
                        variant="primary"
                        loading={busyKey === draft.key}
                        onClick={() =>
                          handlePreview(
                            draft.voice,
                            draft.speed,
                            formatPitch(draft.pitchHz),
                            `Привет! Меня зовут ${draft.display_name}. Вот так звучит мой голос.`,
                            draft.key
                          )
                        }
                      >
                        <Play size={14} />
                        Прослушать голос
                      </Button>

                      {draft.key !== "__NARRATOR__" && (
                        <Button
                          variant="ghost"
                          onClick={async () => {
                            await deleteCharacter(draft.key);
                            setDraft(null);
                            await refresh();
                            notify("Персонаж удалён");
                          }}
                        >
                          <Trash2 size={14} />
                          Удалить
                        </Button>
                      )}
                    </div>
                  </div>
                ) : (
                  <EmptyState
                    icon={<Users size={22} />}
                    title="Выбери персонажа"
                    description="Нажми на любого персонажа слева, чтобы настроить ему голос, тон и скорость."
                  />
                )}
              </div>
            </div>
          </TabsContent>

          {/* ==================== TAB 3: GAMES ==================== */}
          <TabsContent value="games">
            <div className="section-stack" style={{ marginTop: 16 }}>
              <div className="toolbar">
                <div>
                  <div style={{ fontSize: 15, fontWeight: 600 }}>Игры RPG Maker MV / MZ и WOLF RPG Editor</div>
                  <div style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
                    Новые игры подключаются автоматически при запуске, но здесь можно управлять ими вручную.
                  </div>
                </div>
                <div className="control-group">
                  <Button variant="secondary" size="sm" onClick={refreshGames}>
                    <RefreshCw size={13} />
                    Обновить
                  </Button>
                  <Button variant="primary" size="sm" onClick={handlePickGameFolder}>
                    <FolderPlus size={14} />
                    Добавить игру
                  </Button>
                </div>
              </div>

              {games.length === 0 ? (
                <EmptyState
                  icon={<Gamepad2 size={22} />}
                  title="Игры пока не найдены"
                  description="Нажми «Добавить игру» и выбери папку с Game.exe — плагин установится с резервной копией."
                  action={
                    <Button variant="primary" onClick={handlePickGameFolder}>
                      Добавить игру
                    </Button>
                  }
                />
              ) : (
                <div className="feed-list">
                  {games.map((g) => (
                    <div className="game-row" key={g.path}>
                      <div className="game-meta">
                        <div className="game-name">
                          <span>{g.name}</span>
                          <Badge tone="neutral" outline size="sm">
                            {g.engine}
                          </Badge>
                          {g.hooked && (
                            <Badge tone="neutral" size="sm">
                              подключена
                            </Badge>
                          )}
                        </div>
                        <div className="game-path">{g.path}</div>
                      </div>
                      <Switch
                        checked={g.hooked}
                        onCheckedChange={async (checked) => {
                          const res = await toggleGameHook(g.path, checked ? "install" : "uninstall");
                          if (res.ok && res.games) {
                            setGames(res.games);
                            notify(checked ? `Подключено: ${g.name}` : `Отключено: ${g.name}`);
                          } else {
                            notify(res.error || "Ошибка изменения плагина");
                          }
                        }}
                      />
                    </div>
                  ))}
                </div>
              )}
            </div>
          </TabsContent>

          {/* ==================== TAB 4: SETTINGS ==================== */}
          <TabsContent value="settings">
            <div className="section-stack" style={{ marginTop: 16, maxWidth: 680 }}>
              {settings && (
                <>
                  <div className="editor-panel">
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 16, flexWrap: "wrap" }}>
                      <div>
                        <div style={{ fontSize: 14, fontWeight: 600 }}>Движок озвучки</div>
                        <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>
                          Silero v5 — лучшие ударения и вопросы; Silero v4 — чуть быстрее и легче; Edge — облако Microsoft
                        </div>
                      </div>
                      <SegmentedControl
                        label="Движок озвучки"
                        value={
                          settings.tts_engine === "edge"
                            ? "edge"
                            : `silero_${settings.silero_version || state?.silero_status?.version || "v5"}`
                        }
                        onValueChange={async (val) => {
                          if (val === "edge") {
                            await saveSettings({ tts_engine: "edge" });
                            notify("Движок: Edge TTS (облако)");
                          } else if (val === "silero_v4") {
                            await saveSettings({ tts_engine: "silero", silero_version: "v4" });
                            notify("Переключаю на Silero v4 (локально)...");
                          } else {
                            await saveSettings({ tts_engine: "silero", silero_version: "v5" });
                            notify("Переключаю на Silero v5 (локально)...");
                          }
                          await refresh();
                        }}
                        options={[
                          { value: "silero_v5", label: "Silero v5" },
                          { value: "silero_v4", label: "Silero v4" },
                          { value: "edge", label: "Edge TTS" },
                        ]}
                      />
                    </div>

                    <Slider
                      label="Громкость озвучки в игре (до 300%)"
                      min={0}
                      max={3}
                      step={0.1}
                      value={settings.tts_volume ?? 1.8}
                      showValue
                      format={(v) => `${Math.round(v * 100)}%`}
                      marks={[
                        { value: 1, label: "100%" },
                        { value: 2, label: "200%" },
                        { value: 3, label: "300%" },
                      ]}
                      onValueChange={(v) =>
                        setState((prev) =>
                          prev ? { ...prev, settings: { ...prev.settings, tts_volume: v } } : prev
                        )
                      }
                      onValueCommit={async (v) => {
                        await saveSettings({ tts_volume: v });
                        notify(`Громкость: ${Math.round(v * 100)}%`);
                      }}
                    />

                    <Slider
                      label="Общий множитель скорости речи"
                      min={0.7}
                      max={1.5}
                      step={0.05}
                      value={settings.global_speed_mult ?? 1.0}
                      showValue
                      format={(v) => `x${v.toFixed(2)}`}
                      onValueChange={(v) =>
                        setState((prev) =>
                          prev ? { ...prev, settings: { ...prev.settings, global_speed_mult: v } } : prev
                        )
                      }
                      onValueCommit={async (v) => {
                        await saveSettings({ global_speed_mult: v });
                        notify(`Общая скорость: x${v.toFixed(2)}`);
                      }}
                    />

                    <Slider
                      label="Предгенерация вперёд (скользящее окно)"
                      min={0}
                      max={50}
                      step={5}
                      value={settings.prefetch_count ?? 30}
                      showValue
                      format={(v) => (v === 0 ? "Выкл" : `${v} реплик`)}
                      marks={[
                        { value: 0, label: "Выкл" },
                        { value: 15, label: "15" },
                        { value: 30, label: "30" },
                        { value: 50, label: "50" },
                      ]}
                      onValueChange={(v) =>
                        setState((prev) =>
                          prev ? { ...prev, settings: { ...prev.settings, prefetch_count: v } } : prev
                        )
                      }
                      onValueCommit={async (v) => {
                        await saveSettings({ prefetch_count: v });
                        notify(v === 0 ? "Предгенерация выключена" : `Предгенерация: ${v} реплик вперёд`);
                      }}
                    />
                  </div>

                  <div className="switch-row">
                    <div className="switch-info">
                      <strong>Приглушать музыку игры во время речи (Ducking)</strong>
                      <span>Автоматически снижает громкость фоновой музыки до 30%, пока говорит персонаж</span>
                    </div>
                    <Switch
                      checked={settings.duck_bgm ?? true}
                      onCheckedChange={async (checked) => {
                        await saveSettings({ duck_bgm: checked });
                        await refresh();
                        notify(checked ? "Приглушение музыки включено" : "Приглушение музыки выключено");
                      }}
                    />
                  </div>

                  <div className="switch-row">
                    <div className="switch-info">
                      <strong>Автоперевод на русский перед озвучкой</strong>
                      <span>Японские и английские реплики автоматически переводятся на русский</span>
                    </div>
                    <Switch
                      checked={settings.auto_translate ?? true}
                      onCheckedChange={async (checked) => {
                        await saveSettings({ auto_translate: checked });
                        await refresh();
                        notify(checked ? "Автоперевод включён" : "Автоперевод выключен");
                      }}
                    />
                  </div>

                  <div className="switch-row">
                    <div className="switch-info">
                      <strong>Вырезать имя персонажа из начала реплики</strong>
                      <span>Голос сразу читает фразу, не проговаривая «Масиро: ...»</span>
                    </div>
                    <Switch
                      checked={settings.strip_speaker_name ?? true}
                      onCheckedChange={async (checked) => {
                        await saveSettings({ strip_speaker_name: checked });
                        await refresh();
                        notify("Настройка сохранена");
                      }}
                    />
                  </div>

                  <div className="switch-row">
                    <div className="switch-info">
                      <strong>Заглушить рассказчика / системные сообщения</strong>
                      <span>Озвучивать только реплики персонажей, без описаний и системных окон</span>
                    </div>
                    <Switch
                      checked={settings.mute_narrator ?? false}
                      onCheckedChange={async (checked) => {
                        await saveSettings({ mute_narrator: checked });
                        await refresh();
                        notify(checked ? "Рассказчик заглушён" : "Рассказчик включён");
                      }}
                    />
                  </div>

                  <div className="switch-row">
                    <div className="switch-info">
                      <strong>Авто-подключение новых игр (RPG Maker и WOLF RPG)</strong>
                      <span>Фоновый вотчер сам подключает любую новую игру MV / MZ / WOLF RPG Editor при запуске</span>
                    </div>
                    <Switch
                      checked={settings.auto_hook_games ?? true}
                      onCheckedChange={async (checked) => {
                        await saveSettings({ auto_hook_games: checked });
                        await refresh();
                        notify(checked ? "Авто-вотчер включён" : "Авто-вотчер выключен");
                      }}
                    />
                  </div>

                  <div className="switch-row">
                    <div className="switch-info">
                      <strong>Озвучивать буфер обмена для любых игр / VN / Textractor</strong>
                      <span>Подключённые WOLF RPG игры работают сами; этот тумблер включает перехват для любых других игр</span>
                    </div>
                    <Switch
                      checked={settings.clipboard_tts ?? false}
                      onCheckedChange={async (checked) => {
                        await saveSettings({ clipboard_tts: checked });
                        await refresh();
                        notify(checked ? "Перехват буфера обмена включён" : "Перехват буфера обмена выключен");
                      }}
                    />
                  </div>
                </>
              )}
            </div>
          </TabsContent>
        </Tabs>
      </main>

      <AnimatePresence>
        {toast && (
          <motion.div
            key="toast"
            className="toast-banner"
            initial={{ opacity: 0, y: 12, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 8, scale: 0.96 }}
            transition={{ duration: 0.16 }}
          >
            {toast}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
