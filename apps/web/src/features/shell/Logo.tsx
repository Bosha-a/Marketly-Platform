import Image from "next/image";
import React from "react";

/** The full logo in the version that suits the theme. CSS shows one of the two. */
export function Logo({ className = "" }: { className?: string }) {
  return (
    <span className={className}>
      <Image
        className="logo-light"
        src="/brand/logo.svg"
        alt="Marketly"
        width={144}
        height={52}
        unoptimized
        priority
      />
      <Image
        className="logo-dark"
        src="/brand/logo-dark.svg"
        alt="Marketly"
        width={144}
        height={52}
        unoptimized
        priority
      />
    </span>
  );
}
