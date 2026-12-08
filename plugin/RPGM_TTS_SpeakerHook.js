/*:
 * @target MZ MV
 * @plugindesc Universal RPG Maker MV/MZ dialogue speaker hook for local TTS Voice Router (localhost:5055).
 * @author Antigravity TTS Bridge
 *
 * @param ServerUrl
 * @text TTS Router URL
 * @desc Local URL of the TTS voice router /speak endpoint.
 * @default http://127.0.0.1:5055/speak
 *
 * @param Volume
 * @text Voice Volume (0.0 - 1.0)
 * @default 1.0
 *
 * @param Enabled
 * @text Enabled
 * @type boolean
 * @default true
 */

(() => {
    "use strict";

    const PLUGIN_NAME = "RPGM_TTS_SpeakerHook";
    const params = PluginManager.parameters(PLUGIN_NAME);
    const RAW_URL = (params["ServerUrl"] || "http://127.0.0.1:5055/speak").trim();
    const SPEAK_URL = RAW_URL.replace(/\/speaker\/?$/, "/speak");
    const PREFETCH_URL = SPEAK_URL.replace(/\/speak\/?$/, "/prefetch");
    const VOLUME = Math.max(0, Math.min(1, parseFloat(params["Volume"] || "1.0") || 1.0));
    const ENABLED = (params["Enabled"] || "true") !== "false";

    if (!ENABLED) return;

    function getGameTitle() {
        try {
            if (typeof $dataSystem !== "undefined" && $dataSystem && $dataSystem.gameTitle) {
                return String($dataSystem.gameTitle).trim();
            }
        } catch (_) {}
        try {
            return String(document.title || "").trim();
        } catch (_) {}
        return "";
    }

    function resolveActorName(id) {
        try {
            if (typeof $gameActors !== "undefined" && $gameActors) {
                const actor = $gameActors.actor(id);
                if (actor && actor.name()) return actor.name();
            }
            if (typeof $dataActors !== "undefined" && $dataActors && $dataActors[id]) {
                return $dataActors[id].name || "";
            }
        } catch (_) {}
        return "";
    }

    function stripEscapeCodes(str) {
        if (!str) return "";
        return String(str)
            .replace(/\x1b/g, "\\")
            .replace(/\\[A-Za-z0-9_]+\[[^\]]*\[[^\]]*\][^\]]*\]/g, "")
            .replace(/\\[A-Za-z0-9_]+\[[^\]]*\]/g, "")
            .replace(/\\[A-Za-z0-9_]+<[^>]*>/g, "")
            .replace(/\\[A-Za-z{}|!^$.<>]/g, "")
            .trim();
    }

    function resolveInlineVariables(str) {
        if (!str) return "";
        try {
            if (typeof $gameVariables !== "undefined" && $gameVariables) {
                return String(str).replace(/\\v\[(\d+)\]/gi, (_, num) => {
                    const v = $gameVariables.value(parseInt(num, 10));
                    return v !== undefined && v !== null ? String(v) : "";
                });
            }
        } catch (_) {}
        return String(str);
    }

    function resolveInlineActors(str) {
        if (!str) return { text: "", actorId: null };
        let actorId = null;
        const text = resolveInlineVariables(str).replace(/\\n\[(\d+)\]/gi, (_, num) => {
            const id = parseInt(num, 10);
            if (actorId === null) actorId = id;
            return resolveActorName(id) || `Actor${id}`;
        });
        return { text, actorId };
    }

    function extractStandingSprite(text) {
        if (!text) return "";
        const m = String(text).match(/\\F[F0-9]*\[([^\]]+)\]/i);
        return m ? m[1].trim() : "";
    }

    function detectSpeaker(rawText, speakerBox, faceName, faceIndex) {
        const sprite = extractStandingSprite(rawText);
        let speaker = "";
        let actorId = null;
        let source = "narrator";
        let isThought = false;

        // 1. Native MZ speakerName box
        if (speakerBox && speakerBox.trim()) {
            const resolved = resolveInlineActors(speakerBox);
            speaker = stripEscapeCodes(resolved.text);
            actorId = resolved.actorId;
            if (speaker) source = "mz_speaker_box";
        }

        // 2. Yanfly / VisuStella \n<Name> tag (very common in MV)
        if (!speaker) {
            const ym = rawText.match(/\\n[clr]?<([^>]+)>/i);
            if (ym) {
                const resolved = resolveInlineActors(ym[1]);
                speaker = stripEscapeCodes(resolved.text);
                actorId = resolved.actorId;
                if (speaker) source = "yanfly_tag";
            }
        }

        const lines = rawText.split(/\r?\n/);

        // 3. First-line speaker format (e.g. "\n[1]\n「...」" or "\F[r1_a]ルミナ\n「...」")
        if (!speaker && lines.length >= 2) {
            const line0Raw = lines[0];
            const line1Clean = stripEscapeCodes(lines[1]).replace(/^[\s\u3000]+/, "");
            const line1IsSpeech = /^[「『（(«"—―"']/.test(line1Clean);
            if (/^[（(]/.test(line1Clean)) isThought = true;

            const line0Resolved = resolveInlineActors(line0Raw);
            const line0Clean = stripEscapeCodes(line0Resolved.text);

            const line0LooksLikeName =
                line0Clean.length > 0 &&
                line0Clean.length <= 28 &&
                !/[。！？.!?「」『』]/.test(line0Clean);

            if (line0LooksLikeName && (line1IsSpeech || line0Resolved.actorId !== null || /\\F[F0-9]*\[/i.test(line0Raw))) {
                speaker = line0Clean;
                actorId = line0Resolved.actorId;
                source = "first_line";
            }
        }

        // 4. Inline prefix: 【Name】text or Name：text or [Name] text
        if (!speaker && lines.length >= 1) {
            const firstResolved = resolveInlineActors(lines[0]);
            const firstClean = stripEscapeCodes(firstResolved.text);
            const bm = firstClean.match(/^【([^】]{1,24})】/) || firstClean.match(/^\[([^\]]{1,24})\]\s*/);
            if (bm) {
                speaker = bm[1].trim();
                actorId = firstResolved.actorId;
                source = "inline_bracket";
            } else {
                const cm = firstClean.match(/^([^:：。！？.!?「」『』]{1,22})[:：]\s*[「『（("«]?/);
                if (cm && firstClean.length > cm[0].length) {
                    speaker = cm[1].trim();
                    actorId = firstResolved.actorId;
                    source = "inline_colon";
                }
            }
        }

        // 5. Fallback to face portrait graphic
        if (!speaker && faceName) {
            speaker = `face:${faceName}:${faceIndex}`;
            source = "face";
        }

        if (!isThought) {
            const body = lines.length >= 2 && source === "first_line" ? lines.slice(1).join("\n") : rawText;
            const bodyClean = stripEscapeCodes(body).replace(/^[\s\u3000]+/, "");
            if (/^[（(]/.test(bodyClean)) isThought = true;
        }

        return {
            game_title: getGameTitle(),
            speaker: speaker || "__NARRATOR__",
            actor_id: actorId,
            sprite: sprite,
            face: faceName ? `${faceName}:${faceIndex}` : "",
            source: source,
            is_thought: isThought,
            raw_text: resolveInlineActors(rawText).text,
            timestamp: Date.now()
        };
    }

    let lastSignature = "";
    let lastSentAt = 0;
    let currentAudio = null;
    let currentAudioUrl = null;
    let currentAbort = null;
    let requestSeq = 0;
    let audioCtx = null;
    let bgmDucked = false;
    let livePrefetchCount = 30;
    let lastConfigVersion = "";

    function setBgmDuck(duckFactor) {
        try {
            if (typeof AudioManager === "undefined" || !AudioManager || !AudioManager._bgmBuffer) return;
            const baseVol = (AudioManager._bgmVolume !== undefined ? AudioManager._bgmVolume : 100) / 100;
            const cfgVol = AudioManager._currentBgm ? (AudioManager._currentBgm.volume || 90) / 100 : 1;
            AudioManager._bgmBuffer.volume = baseVol * cfgVol * duckFactor;
            bgmDucked = duckFactor < 0.99;
        } catch (_) {}
    }

    function restoreBgm() {
        if (!bgmDucked) return;
        setBgmDuck(1.0);
        bgmDucked = false;
    }

    function stopCurrentAudio() {
        if (currentAbort) {
            try { currentAbort.abort(); } catch (_) {}
            currentAbort = null;
        }
        if (currentAudio) {
            try {
                currentAudio.pause();
                currentAudio.currentTime = 0;
            } catch (_) {}
            currentAudio = null;
        }
        if (currentAudioUrl) {
            try { URL.revokeObjectURL(currentAudioUrl); } catch (_) {}
            currentAudioUrl = null;
        }
        restoreBgm();
    }

    function playWithGain(url, gainVal, duckFactor, speedVal) {
        const audio = new Audio(url);
        currentAudio = audio;
        currentAudioUrl = url;

        const rate = Math.max(0.5, Math.min(2.0, speedVal || 1.0));
        audio.playbackRate = rate;
        try {
            audio.preservesPitch = true;
            audio.webkitPreservesPitch = true;
        } catch (_) {}

        if (gainVal > 1.01) {
            try {
                const Ctx = window.AudioContext || window.webkitAudioContext;
                if (!audioCtx && Ctx) audioCtx = new Ctx();
                if (audioCtx) {
                    if (audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
                    const src = audioCtx.createMediaElementSource(audio);
                    const gain = audioCtx.createGain();
                    gain.gain.value = Math.min(3.0, gainVal);
                    src.connect(gain);
                    gain.connect(audioCtx.destination);
                    audio.volume = 1.0;
                } else {
                    audio.volume = 1.0;
                }
            } catch (_) {
                audio.volume = 1.0;
            }
        } else {
            audio.volume = Math.max(0, Math.min(1, gainVal));
        }

        if (duckFactor < 0.99) setBgmDuck(duckFactor);

        audio.onended = () => {
            if (currentAudio === audio) {
                try { URL.revokeObjectURL(url); } catch (_) {}
                currentAudio = null;
                currentAudioUrl = null;
                restoreBgm();
            }
        };
        audio.onerror = () => restoreBgm();
        audio.play().catch(() => restoreBgm());
    }

    function speakViaRouter(payload) {
        const sig = `${payload.speaker}|${payload.raw_text}`;
        const now = Date.now();
        if (sig === lastSignature && now - lastSentAt < 200) return;
        lastSignature = sig;
        lastSentAt = now;

        stopCurrentAudio();
        const mySeq = ++requestSeq;
        const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
        currentAbort = controller;

        try {
            let liveVol = VOLUME;
            let duckFactor = 0.35;
            let liveSpeed = 1.0;
            fetch(SPEAK_URL, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
                signal: controller ? controller.signal : undefined
            })
                .then((res) => {
                    if (!res.ok || res.status === 204 || mySeq !== requestSeq) return null;
                    const hdrVol = parseFloat(res.headers.get("X-TTS-Volume"));
                    if (!isNaN(hdrVol)) liveVol = Math.max(0, Math.min(3.0, hdrVol));
                    const hdrDuck = parseFloat(res.headers.get("X-TTS-Duck"));
                    if (!isNaN(hdrDuck)) duckFactor = Math.max(0.1, Math.min(1.0, hdrDuck));
                    const hdrSpd = parseFloat(res.headers.get("X-TTS-Speed"));
                    if (!isNaN(hdrSpd)) liveSpeed = Math.max(0.5, Math.min(2.0, hdrSpd));
                    const hdrPre = parseInt(res.headers.get("X-TTS-Prefetch"), 10);
                    if (!isNaN(hdrPre)) livePrefetchCount = Math.max(0, Math.min(50, hdrPre));
                    const hdrVer = res.headers.get("X-TTS-Config-Version");
                    if (hdrVer && lastConfigVersion && hdrVer !== lastConfigVersion) {
                        prefetchedRecent.clear();
                        prefetchUpcoming(payload.raw_text);
                    }
                    if (hdrVer) lastConfigVersion = hdrVer;
                    return res.blob();
                })
                .then((blob) => {
                    if (!blob || blob.size < 100 || mySeq !== requestSeq) return;
                    const url = URL.createObjectURL(blob);
                    playWithGain(url, liveVol, duckFactor, liveSpeed);
                })
                .catch(() => {});
        } catch (_) {}
    }

    const prefetchedRecent = new Map();

    function getActiveInterpreter() {
        try {
            let interp = null;
            if (typeof $gameParty !== "undefined" && $gameParty && $gameParty.inBattle() && typeof $gameTroop !== "undefined" && $gameTroop) {
                interp = $gameTroop._interpreter;
            } else if (typeof $gameMap !== "undefined" && $gameMap) {
                interp = $gameMap._interpreter;
            }
            while (interp && interp._childInterpreter) {
                interp = interp._childInterpreter;
            }
            return interp && interp._list ? interp : null;
        } catch (_) {
            return null;
        }
    }

    function collectUpcomingDialogues(maxCount, currentRawText) {
        const items = [];
        if (maxCount <= 0) return items;
        try {
            const interp = getActiveInterpreter();
            if (!interp || !Array.isArray(interp._list)) return items;
            const list = interp._list;
            // IMPORTANT: by the time Window_Message.startMessage runs, command101 has ALREADY
            // advanced interp._index to the NEXT command (often the very next 101!).
            // Starting at interp._index (not +1) ensures Line #2 is NEVER skipped.
            const startIdx = Math.max(0, interp._index || 0);

            // Only stop at true hard exits / map transfers / player choices
            const STOP_CODES = new Set([0, 102, 103, 104, 115, 119, 201, 353, 354]);

            let i = startIdx;
            const limit = Math.min(list.length, startIdx + 550);
            while (i < limit && items.length < maxCount) {
                const cmd = list[i];
                if (!cmd) break;
                if (STOP_CODES.has(cmd.code)) break;

                if (cmd.code === 101) {
                    const p = cmd.parameters || [];
                    const faceName = p[0] || "";
                    const faceIndex = p[1] || 0;
                    const speakerBox = p[4] || "";
                    const lines = [];
                    let j = i + 1;
                    while (j < list.length && list[j] && list[j].code === 401) {
                        lines.push((list[j].parameters && list[j].parameters[0]) || "");
                        j++;
                    }
                    const rawText = lines.join("\n");
                    if (rawText.trim() && rawText !== currentRawText) {
                        items.push(detectSpeaker(rawText, speakerBox, faceName, faceIndex));
                    }
                    i = j;
                } else {
                    i++;
                }
            }
        } catch (_) {}
        return items;
    }

    function prefetchUpcoming(currentRawText) {
        const upcoming = collectUpcomingDialogues(livePrefetchCount, currentRawText);
        if (!upcoming.length) return;
        const now = Date.now();
        // Prune old signatures (10-min sliding window TTL)
        for (const [k, ts] of prefetchedRecent.entries()) {
            if (now - ts > 600000) prefetchedRecent.delete(k);
        }
        const fresh = upcoming.filter((it) => {
            const sig = `${it.speaker}|${it.raw_text}`;
            if (prefetchedRecent.has(sig)) return false;
            prefetchedRecent.set(sig, now);
            return true;
        });
        if (!fresh.length) return;

        setTimeout(() => {
            try {
                fetch(PREFETCH_URL, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ items: fresh })
                }).catch(() => {});
            } catch (_) {}
        }, 40);
    }

    const _Window_Message_startMessage = Window_Message.prototype.startMessage;
    Window_Message.prototype.startMessage = function () {
        try {
            const rawText = $gameMessage ? $gameMessage.allText() : "";
            if (rawText && rawText.trim()) {
                const speakerBox =
                    typeof $gameMessage.speakerName === "function"
                        ? $gameMessage.speakerName()
                        : "";
                const faceName =
                    typeof $gameMessage.faceName === "function"
                        ? $gameMessage.faceName()
                        : "";
                const faceIndex =
                    typeof $gameMessage.faceIndex === "function"
                        ? $gameMessage.faceIndex()
                        : 0;
                const payload = detectSpeaker(rawText, speakerBox, faceName, faceIndex);
                speakViaRouter(payload);
                prefetchUpcoming(rawText);
            }
        } catch (_) {}

        _Window_Message_startMessage.call(this);
    };

    // Also hook PhoneChatMessage live bubbles (MZ plugin command AddMessage) if present
    if (typeof PluginManager !== "undefined" && typeof PluginManager.callCommand === "function") {
        const _PluginManager_callCommand = PluginManager.callCommand;
        PluginManager.callCommand = function (self, pluginName, commandName, args) {
            try {
                if (pluginName === "PhoneChatMessage" && commandName === "AddMessage" && args && args.text) {
                    const txt = String(args.text).trim();
                    if (txt) {
                        const spType = String(args.speakerType || "other").toLowerCase();
                        const speakerName = spType === "self" ? "Phone (Self)" : "Phone (Other)";
                        speakViaRouter(detectSpeaker(txt, speakerName, "", 0));
                    }
                }
            } catch (_) {}
            return _PluginManager_callCommand.apply(this, arguments);
        };
    }
})();
