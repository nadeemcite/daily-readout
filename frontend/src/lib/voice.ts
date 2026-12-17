// Every voice on the page is the Phonon model. Pre-built clips (made when the edition is generated)
// play from /media; text without a clip is synthesized on demand by the local audio server through
// POST /api/speak. The browser's own speech voice is never used.
import type { ReadAudio } from "./types";

export interface VoiceSnap {
  speaking: string | null; // key of the button that is playing ("word", "ex0", "story", "w:apple", "tip")
  loading: string | null;
  reading: number; // story word index being read by the story track, -1 when none
  failed: string | null;
}

export class Voice {
  private snap: VoiceSnap = { speaking: null, loading: null, reading: -1, failed: null };
  private subs = new Set<() => void>();
  private onDemand = new Map<string, Promise<string>>();
  private clipAudio: HTMLAudioElement | null = null;
  private story: HTMLAudioElement | null = null;
  private frame = 0;
  private want: string | null = null; // the last button tapped

  constructor(private clips: Record<string, string>, private say: Record<string, string>, private ra: ReadAudio | null) {}

  subscribe = (fn: () => void) => {
    this.subs.add(fn);
    return () => this.subs.delete(fn);
  };
  getSnapshot = () => this.snap;
  private set(p: Partial<VoiceSnap>) {
    this.snap = { ...this.snap, ...p };
    this.subs.forEach((f) => f());
  }

  private phononUrl(text: string): Promise<string> {
    let p = this.onDemand.get(text);
    if (!p) {
      p = fetch("/api/speak", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) })
        .then(async (r) => {
          if (!r.ok) {
            const j = await r.json().catch(() => ({}));
            throw new Error(j.error || "audio unavailable");
          }
          return URL.createObjectURL(await r.blob());
        });
      p.catch(() => this.onDemand.delete(text)); // let a later tap try again
      this.onDemand.set(text, p);
    }
    return p;
  }

  stop = () => {
    this.want = null;
    if (this.clipAudio) this.clipAudio.pause();
    if (this.story && !this.story.paused) this.story.pause();
    this.set({ speaking: null, loading: null });
  };

  /** Tap a speak button. Tapping the one that is playing stops it. `as` = which button shows "speaking". */
  toggle = (key: string, as?: string) => {
    const btn = as || key;
    if (this.snap.speaking === btn) {
      this.stop();
      return;
    }
    if (key === "story" && this.ra && !this.ra.broken) {
      this.playStory();
      return;
    }
    void this.playClip(key, btn);
  };

  async playClip(key: string, btn: string) {
    this.stop();
    this.want = btn;
    this.set({ speaking: btn, failed: null });
    let src = this.clips[key];
    try {
      if (!src) {
        const text = this.say[key];
        if (!text) throw new Error("no text");
        this.set({ loading: btn });
        src = await this.phononUrl(text);
        if (this.want === btn) this.set({ loading: null });
      }
      if (this.want !== btn) return; // another button was tapped while this one loaded
      const a = (this.clipAudio = new Audio(src)); // one element per play: a late event can't touch the next one
      const done = () => {
        if (this.clipAudio === a && this.snap.speaking === btn) this.set({ speaking: null });
      };
      a.addEventListener("ended", done);
      a.addEventListener("pause", done);
      a.addEventListener("error", done);
      await a.play();
    } catch {
      if (this.want === btn) this.set({ speaking: null, loading: null, failed: btn });
    }
  }

  // Read-Aloud with the pre-built track: the voice reads a spoken script ("sixty" for "60"); each display
  // word belongs to a sentence with known start/end times; words inside share its time by spoken length.
  private playStory() {
    const ra = this.ra!;
    if (!this.story) {
      const a = (this.story = new Audio(ra.src));
      a.preload = "auto";
      const bySent: number[][] = ra.sentences.map(() => []);
      ra.sentenceOf.forEach((si, wi) => bySent[si]?.push(wi));
      const follow = () => {
        const t = a.currentTime;
        const si = ra.sentences.findIndex(([s, e]) => t >= s && t < e);
        let wi = -1;
        if (si >= 0) {
          const [s, e] = ra.sentences[si];
          const ws = bySent[si];
          const total = ws.reduce((n, w) => n + ra.weights[w], 0);
          let pos = ((t - s) / (e - s)) * total;
          wi = ws[ws.length - 1];
          for (const w of ws) {
            pos -= ra.weights[w];
            if (pos < 0) {
              wi = w;
              break;
            }
          }
        }
        if (wi !== this.snap.reading) this.set({ reading: wi });
        if (!a.paused) this.frame = requestAnimationFrame(follow);
      };
      a.addEventListener("play", () => {
        this.set({ speaking: "story" });
        cancelAnimationFrame(this.frame);
        this.frame = requestAnimationFrame(follow);
      });
      a.addEventListener("pause", () => {
        if (this.snap.speaking === "story") this.set({ speaking: null });
        cancelAnimationFrame(this.frame);
      });
      a.addEventListener("ended", () => {
        this.set({ speaking: null, reading: -1 });
        a.currentTime = 0;
      });
      a.addEventListener("error", () => {
        ra.broken = true;
        this.set({ speaking: null, reading: -1 });
      });
    }
    this.stop();
    this.want = "story";
    this.story.play().catch(() => {});
  }
}
