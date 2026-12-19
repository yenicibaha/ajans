import React, { useEffect, useState } from "react";
import {
  AbsoluteFill,
  Audio,
  CalculateMetadataFunction,
  Img,
  Sequence,
  continueRender,
  delayRender,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export type UniversalReelScene = {
  duration: number;
  onScreen: string;
  voiceover?: string;
  badge?: string;
  imageFile?: string | null;
  screenFile?: string | null;
  audioFile?: string | null;
};

export type UniversalReelPalette = {
  primary: string;
  dark: string;
  gold: string;
  cream: string;
  ink: string;
  accent: string;
};

export type UniversalReelProps = {
  campaignId: string;
  title: string;
  brandName: string;
  theme: "pixel" | "editorial" | "spotlight";
  cta: string;
  fontFile?: string | null;
  logoFile?: string | null;
  palette?: Partial<UniversalReelPalette>;
  scenes: UniversalReelScene[];
};

const DEFAULT_PALETTE: UniversalReelPalette = {
  primary: "#4A7C3F",
  dark: "#2F5227",
  gold: "#C8A951",
  cream: "#F4F1E8",
  ink: "#1A1A1A",
  accent: "#D7263D",
};

export const DEFAULT_REEL_PROPS: UniversalReelProps = {
  campaignId: "DEMO-REEL",
  title: "Zeytin — 1 Fiyatına 3 Lezzet",
  brandName: "ZEYTİN",
  theme: "pixel",
  cta: "Zeytin'den Ayırt",
  fontFile: null,
  logoFile: null,
  palette: DEFAULT_PALETTE,
  scenes: [
    {
      duration: 4,
      onScreen: "Akşam fırınından sıcak sürpriz",
      voiceover: "İzmir'de gün sonu taze fırın lezzetleri çöpe değil sofrana geliyor.",
      badge: "%50–70 indirim",
    },
    {
      duration: 4,
      onScreen: "1 fiyatına 3 taze lezzet",
      voiceover: "Haritadan mahallendeki fırını seç ve sürpriz paketini tek dokunuşla ayırt.",
      badge: "Teslimde öde",
    },
    {
      duration: 4,
      onScreen: "Her pakette 2,5 kg CO₂ önle",
      voiceover: "Hem bütçeni koru hem de gıda israfının önüne geç.",
      badge: "Zeytinle Ölç",
    },
    {
      duration: 3,
      onScreen: "Karekodla kasadan hemen teslim al",
      voiceover: "Akşam saatini kaçırma, paketini şimdi ayırt.",
    },
  ],
};

export const REEL_FPS = 30;

export const calculateUniversalReelMetadata: CalculateMetadataFunction<
  UniversalReelProps
> = async ({ props }) => {
  const scenes = props.scenes && props.scenes.length > 0 ? props.scenes : DEFAULT_REEL_PROPS.scenes;
  const totalSec = scenes.reduce((acc, sc) => acc + Math.max(1.5, Number(sc.duration) || 3), 0);
  return {
    fps: REEL_FPS,
    width: 1080,
    height: 1920,
    durationInFrames: Math.max(90, Math.round(totalSec * REEL_FPS)),
  };
};

const ACCENT_TOKEN_RE = /(\%\d+[–-]?\d*|\d+[.,]?\d*\s*(?:TL|kg|CO₂|dk)|\b1\s+fiyatına\s+3\b)/gi;

const HighlightedText: React.FC<{ text: string; accent: string }> = ({ text, accent }) => {
  const parts = String(text || "").split(ACCENT_TOKEN_RE);
  return (
    <>
      {parts.map((part, idx) =>
        idx % 2 === 1 ? (
          <span key={idx} style={{ color: accent }}>
            {part}
          </span>
        ) : (
          <React.Fragment key={idx}>{part}</React.Fragment>
        ),
      )}
    </>
  );
};

const PixelWipeTransition: React.FC<{ color: string }> = ({ color }) => {
  const frame = useCurrentFrame();
  const step = Math.floor(frame / 2);
  if (step > 5) return null;
  const cells: React.ReactNode[] = [];
  for (let r = 0; r < 16; r++) {
    for (let c = 0; c < 9; c++) {
      if ((r * 5 + c * 3) % 6 >= step) {
        cells.push(
          <div
            key={`${r}-${c}`}
            style={{
              position: "absolute",
              left: c * 120,
              top: r * 120,
              width: 120,
              height: 120,
              background: color,
            }}
          />,
        );
      }
    }
  }
  return <AbsoluteFill style={{ pointerEvents: "none" }}>{cells}</AbsoluteFill>;
};

const SceneBackground: React.FC<{
  imageFile?: string | null;
  durationFrames: number;
  isPixel: boolean;
  palette: UniversalReelPalette;
  sceneIndex: number;
}> = ({ imageFile, durationFrames, isPixel, palette, sceneIndex }) => {
  const frame = useCurrentFrame();
  const scale = interpolate(frame, [0, durationFrames], sceneIndex % 2 === 0 ? [1, 1.08] : [1.08, 1], {
    extrapolateRight: "clamp",
  });
  const panY = interpolate(frame, [0, durationFrames], [0, sceneIndex % 2 === 0 ? -24 : 24], {
    extrapolateRight: "clamp",
  });

  if (imageFile) {
    return (
      <AbsoluteFill style={{ background: palette.dark, overflow: "hidden" }}>
        <AbsoluteFill style={{ transform: `scale(${scale}) translateY(${panY}px)` }}>
          <Img
            src={staticFile(imageFile)}
            style={{
              width: "100%",
              height: "100%",
              objectFit: "cover",
              imageRendering: isPixel ? "pixelated" : "auto",
            }}
          />
        </AbsoluteFill>
        <AbsoluteFill
          style={{
            background: `linear-gradient(180deg, rgba(16,24,15,0.58) 0%, rgba(16,24,15,0.22) 45%, rgba(16,24,15,0.72) 100%)`,
          }}
        />
      </AbsoluteFill>
    );
  }

  return (
    <AbsoluteFill
      style={{
        background: isPixel
          ? palette.dark
          : `radial-gradient(circle at 30% 25%, ${palette.primary}, ${palette.dark} 68%, #0f1810)`,
        overflow: "hidden",
      }}
    >
      <AbsoluteFill
        style={{
          transform: `scale(${scale})`,
          backgroundImage: `linear-gradient(to right, ${palette.primary} 2px, transparent 2px), linear-gradient(to bottom, ${palette.primary} 2px, transparent 2px)`,
          backgroundSize: isPixel ? "44px 44px" : "64px 64px",
          opacity: isPixel ? 0.38 : 0.16,
        }}
      />
    </AbsoluteFill>
  );
};

const SceneView: React.FC<{
  scene: UniversalReelScene;
  sceneIndex: number;
  totalScenes: number;
  durationFrames: number;
  theme: UniversalReelProps["theme"];
  palette: UniversalReelPalette;
  fontFamily: string;
  brandName: string;
  logoFile?: string | null;
  cta: string;
}> = ({
  scene,
  sceneIndex,
  totalScenes,
  durationFrames,
  theme,
  palette,
  fontFamily,
  brandName,
  logoFile,
  cta,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const isPixel = theme === "pixel";
  const isLast = sceneIndex === totalScenes - 1;

  const quantize = (v: number) => (isPixel ? Math.round(v * 6) / 6 : v);
  const cardEnter = quantize(
    Math.min(
      1,
      Math.max(0, spring({ frame: frame - 2, fps, config: { damping: 14, stiffness: 165 } })),
    ),
  );
  const badgeEnter = quantize(
    Math.min(
      1,
      Math.max(0, spring({ frame: frame - 7, fps, config: { damping: 13, stiffness: 170 } })),
    ),
  );
  const phoneEnter = quantize(
    Math.min(
      1,
      Math.max(0, spring({ frame: frame - 5, fps, config: { damping: 15, stiffness: 150 } })),
    ),
  );

  const cardStyle = (bg: string, shadow = palette.ink): React.CSSProperties =>
    isPixel
      ? {
          background: bg,
          border: `3px solid ${palette.ink}`,
          borderRadius: 6,
          boxShadow: `10px 10px 0 ${shadow}`,
        }
      : {
          background: bg,
          border: `2px solid rgba(255,255,255,0.22)`,
          borderRadius: 24,
          boxShadow: `0 22px 48px rgba(0,0,0,0.42)`,
        };

  const hasScreen = Boolean(scene.screenFile);

  return (
    <AbsoluteFill>
      <SceneBackground
        imageFile={scene.imageFile}
        durationFrames={durationFrames}
        isPixel={isPixel}
        palette={palette}
        sceneIndex={sceneIndex}
      />

      {scene.audioFile ? <Audio src={staticFile(scene.audioFile)} /> : null}

      {/* Top Safe-Zone Header (clear top 12% = 230px) */}
      <div
        style={{
          position: "absolute",
          top: 236,
          left: 68,
          right: 68,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
        }}
      >
        <div
          style={{
            ...cardStyle(palette.cream),
            height: 62,
            padding: "0 18px",
            display: "flex",
            alignItems: "center",
            gap: 12,
          }}
        >
          {logoFile ? (
            <Img
              src={staticFile(logoFile)}
              style={{
                width: 40,
                height: 40,
                objectFit: "contain",
                imageRendering: isPixel ? "pixelated" : "auto",
              }}
            />
          ) : null}
          <span
            style={{
              fontFamily,
              fontSize: isPixel ? 38 : 28,
              fontWeight: 800,
              color: palette.ink,
              letterSpacing: "0.03em",
            }}
          >
            {brandName}
          </span>
        </div>

        <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
          {Array.from({ length: totalScenes }).map((_, idx) => {
            const fill =
              idx === sceneIndex
                ? palette.accent
                : idx < sceneIndex
                  ? palette.gold
                  : palette.cream;
            return (
              <div
                key={idx}
                style={{
                  width: Math.max(26, Math.min(52, Math.floor(240 / totalScenes))),
                  height: 18,
                  background: fill,
                  border: `2px solid ${palette.ink}`,
                  borderRadius: isPixel ? 4 : 99,
                  boxShadow: isPixel ? `4px 4px 0 ${palette.ink}` : "none",
                }}
              />
            );
          })}
        </div>
      </div>

      {/* Main Headline Card */}
      <div
        style={{
          ...cardStyle(palette.cream),
          position: "absolute",
          top: 326,
          left: 68,
          right: 68,
          padding: "24px 30px",
          fontFamily,
          fontSize: isPixel ? 82 : 62,
          fontWeight: isPixel ? 400 : 900,
          lineHeight: 1.06,
          color: palette.ink,
          textAlign: "center",
          transform: `translateY(${(1 - cardEnter) * -90}px) scale(${0.92 + cardEnter * 0.08})`,
          opacity: cardEnter,
        }}
      >
        <HighlightedText text={scene.onScreen} accent={palette.accent} />
      </div>

      {/* Optional Accent Badge */}
      {scene.badge ? (
        <div
          style={{
            ...cardStyle(palette.accent),
            position: "absolute",
            top: hasScreen ? 535 : 565,
            left: 68,
            padding: "14px 28px",
            fontFamily,
            fontSize: isPixel ? 54 : 40,
            fontWeight: isPixel ? 400 : 800,
            color: palette.cream,
            transform: `scale(${badgeEnter})`,
            transformOrigin: "left center",
          }}
        >
          {scene.badge}
        </div>
      ) : null}

      {/* Real App Screen Frame (Spotlight or attached screenFile) */}
      {hasScreen && !isLast ? (
        <div
          style={{
            position: "absolute",
            top: scene.badge ? 635 : 560,
            left: 0,
            right: 0,
            display: "flex",
            justifyContent: "center",
            transform: `translateY(${(1 - phoneEnter) * 120}px) scale(${0.9 + phoneEnter * 0.1})`,
            opacity: phoneEnter,
          }}
        >
          <div
            style={{
              ...cardStyle(palette.ink),
              width: 430,
              height: 760,
              padding: 12,
              borderRadius: isPixel ? 10 : 38,
              overflow: "hidden",
            }}
          >
            <Img
              src={staticFile(scene.screenFile!)}
              style={{
                width: "100%",
                height: "100%",
                objectFit: "cover",
                borderRadius: isPixel ? 4 : 28,
              }}
            />
          </div>
        </div>
      ) : null}

      {/* Final Scene CTA Lockup */}
      {isLast && cta ? (
        <div
          style={{
            position: "absolute",
            top: 740,
            left: 68,
            right: 68,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 32,
          }}
        >
          {logoFile ? (
            <div
              style={{
                ...cardStyle(palette.cream),
                width: 220,
                height: 220,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                transform: `scale(${phoneEnter})`,
              }}
            >
              <Img
                src={staticFile(logoFile)}
                style={{
                  width: 152,
                  height: 152,
                  objectFit: "contain",
                  imageRendering: isPixel ? "pixelated" : "auto",
                }}
              />
            </div>
          ) : null}
          <div
            style={{
              ...cardStyle(palette.accent),
              padding: "24px 46px",
              fontFamily,
              fontSize: isPixel ? 68 : 50,
              fontWeight: isPixel ? 400 : 900,
              color: palette.cream,
              textAlign: "center",
              transform: `scale(${badgeEnter})`,
            }}
          >
            {cta}
          </div>
        </div>
      ) : null}

      {/* Voiceover Subtitle Strip above Bottom 20% Safe Zone (bottom: 392px) */}
      {scene.voiceover ? (
        <div
          style={{
            position: "absolute",
            bottom: 396,
            left: 68,
            right: 68,
            display: "flex",
            justifyContent: "center",
          }}
        >
          <div
            style={{
              background: "rgba(26, 26, 26, 0.88)",
              border: `2px solid ${palette.gold}`,
              borderRadius: isPixel ? 6 : 18,
              padding: "16px 26px",
              color: palette.cream,
              fontFamily: isPixel ? fontFamily : '"Inter", -apple-system, sans-serif',
              fontSize: isPixel ? 42 : 34,
              lineHeight: 1.22,
              textAlign: "center",
              maxWidth: 920,
            }}
          >
            {scene.voiceover}
          </div>
        </div>
      ) : null}

      {sceneIndex > 0 && isPixel ? <PixelWipeTransition color={palette.dark} /> : null}
    </AbsoluteFill>
  );
};

export const UniversalReel: React.FC<UniversalReelProps> = (rawProps) => {
  const props: UniversalReelProps = {
    ...DEFAULT_REEL_PROPS,
    ...rawProps,
    scenes:
      rawProps.scenes && rawProps.scenes.length > 0
        ? rawProps.scenes
        : DEFAULT_REEL_PROPS.scenes,
  };
  const palette: UniversalReelPalette = {
    ...DEFAULT_PALETTE,
    ...(props.palette || {}),
  };
  const isPixel = props.theme === "pixel";
  const [fontHandle] = useState(() => (props.fontFile ? delayRender("reel-font") : null));

  useEffect(() => {
    if (!props.fontFile || fontHandle === null) return;
    new FontFace("ReelBrandFont", `url(${staticFile(props.fontFile)})`)
      .load()
      .then((loaded) => {
        document.fonts.add(loaded);
        continueRender(fontHandle);
      })
      .catch(() => {
        // Never crash a render if the optional brand font fails: gracefully fall back.
        continueRender(fontHandle);
      });
  }, [props.fontFile, fontHandle]);

  const fontFamily = props.fontFile
    ? '"ReelBrandFont", "Jersey10", "Courier New", monospace'
    : isPixel
      ? '"Jersey10", "Courier New", monospace'
      : '"Inter", -apple-system, BlinkMacSystemFont, sans-serif';

  let cursor = 0;
  return (
    <AbsoluteFill style={{ background: palette.dark }}>
      {props.scenes.map((scene, idx) => {
        const from = cursor;
        const durationFrames = Math.max(45, Math.round((Number(scene.duration) || 3) * REEL_FPS));
        cursor += durationFrames;
        return (
          <Sequence key={idx} from={from} durationInFrames={durationFrames}>
            <SceneView
              scene={scene}
              sceneIndex={idx}
              totalScenes={props.scenes.length}
              durationFrames={durationFrames}
              theme={props.theme || "pixel"}
              palette={palette}
              fontFamily={fontFamily}
              brandName={props.brandName || "ZEYTİN"}
              logoFile={props.logoFile}
              cta={props.cta}
            />
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
};
