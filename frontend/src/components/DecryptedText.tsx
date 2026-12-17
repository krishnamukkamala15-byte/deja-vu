import { useEffect, useRef, useState } from "react";
import { motion } from "motion/react";

interface DecryptedTextProps {
  text: string;
  speed?: number;
  maxIterations?: number;
  sequential?: boolean;
  revealDirection?: "start" | "end" | "center" | "random";
  characters?: string;
  className?: string;
  encryptedClassName?: string;
  animateOn?: "view" | "hover";
}

/** React Bits DecryptedText component (Effect 2 of 3). */
export function DecryptedText({
  text,
  speed = 38,
  maxIterations = 10,
  sequential = true,
  revealDirection = "start",
  characters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789#$%&*",
  className = "",
  encryptedClassName = "decrypted-char",
  animateOn = "view",
}: DecryptedTextProps) {
  const [displayText, setDisplayText] = useState(text);
  const [isScrambling, setIsScrambling] = useState(false);
  const [revealedIndices, setRevealedIndices] = useState<Set<number>>(new Set());
  const [hasAnimated, setHasAnimated] = useState(false);
  const containerRef = useRef<HTMLSpanElement | null>(null);

  useEffect(() => {
    let interval: number | undefined;
    let currentIteration = 0;
    const availableChars = characters.split("");

    const getNextIndex = (revealedSet: Set<number>): number | null => {
      const len = text.length;
      if (revealDirection === "end") {
        for (let i = len - 1; i >= 0; i--) {
          if (!revealedSet.has(i)) return i;
        }
        return null;
      }
      if (revealDirection === "center") {
        const mid = Math.floor(len / 2);
        for (let offset = 0; offset <= mid; offset++) {
          const left = mid - offset;
          const right = mid + offset;
          if (left >= 0 && !revealedSet.has(left)) return left;
          if (right < len && !revealedSet.has(right)) return right;
        }
        return null;
      }
      for (let i = 0; i < len; i++) {
        if (!revealedSet.has(i)) return i;
      }
      return null;
    };

    if (isScrambling) {
      if (sequential) {
        interval = window.setInterval(() => {
          setRevealedIndices((prev) => {
            if (prev.size < text.length) {
              const nextIdx = getNextIndex(prev);
              const updated = new Set(prev);
              if (nextIdx !== null) updated.add(nextIdx);

              setDisplayText(
                text
                  .split("")
                  .map((char, i) => {
                    if (char === " ") return " ";
                    if (updated.has(i)) return text[i];
                    return availableChars[Math.floor(Math.random() * availableChars.length)];
                  })
                  .join(""),
              );
              return updated;
            }
            window.clearInterval(interval);
            setIsScrambling(false);
            return prev;
          });
        }, speed);
      } else {
        interval = window.setInterval(() => {
          setDisplayText(
            text
              .split("")
              .map((char, i) => {
                if (char === " ") return " ";
                if (revealedIndices.has(i)) return text[i];
                return availableChars[Math.floor(Math.random() * availableChars.length)];
              })
              .join(""),
          );
          currentIteration++;
          if (currentIteration >= maxIterations) {
            window.clearInterval(interval);
            setDisplayText(text);
            setIsScrambling(false);
          }
        }, speed);
      }
    } else {
      setDisplayText(text);
    }

    return () => {
      if (interval !== undefined) window.clearInterval(interval);
    };
  }, [isScrambling, text, speed, maxIterations, sequential, revealDirection, characters]);

  useEffect(() => {
    if (animateOn !== "view") return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting && !hasAnimated) {
          setIsScrambling(true);
          setHasAnimated(true);
        }
      },
      { threshold: 0.1 },
    );
    if (containerRef.current) observer.observe(containerRef.current);
    return () => observer.disconnect();
  }, [animateOn, hasAnimated]);

  return (
    <motion.span
      ref={containerRef}
      className={className}
      onMouseEnter={() => {
        if (animateOn === "hover") {
          setRevealedIndices(new Set());
          setIsScrambling(true);
        }
      }}
    >
      {displayText.split("").map((char, index) => {
        const isRevealed =
          revealedIndices.has(index) || displayText === text || !isScrambling;
        return (
          <span key={index} className={!isRevealed ? encryptedClassName : undefined}>
            {char}
          </span>
        );
      })}
    </motion.span>
  );
}
