/**
 * The moving backdrop of the full-screen pages (sign in, My sites, the design step): two soft
 * glows in the accent colour and a word as a giant outline drifting behind the content. Purely
 * decorative.
 */
export function SceneBackdrop({ word }: { word: string }) {
  return (
    <div className="scene-backdrop" aria-hidden="true">
      <span className="scene-backdrop__glow scene-backdrop__glow--a" />
      <span className="scene-backdrop__glow scene-backdrop__glow--b" />
      <div className="scene-backdrop__word">
        <span>{word}</span>
        <span>{word}</span>
      </div>
    </div>
  );
}

/** A heading's text, one span per letter, so the letters can rise in turn. */
export function RisingLetters({ text, step = 35 }: { text: string; step?: number }) {
  return (
    <>
      {Array.from(text).map((letter, index) => (
        <span key={index} className="rising-letter" style={{ animationDelay: `${index * step}ms` }}>
          {letter === " " ? " " : letter}
        </span>
      ))}
    </>
  );
}
