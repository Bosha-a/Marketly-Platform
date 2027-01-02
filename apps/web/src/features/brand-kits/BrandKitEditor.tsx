"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useState } from "react";
import { ErrorNotice } from "@/components/ErrorNotice";
import { BrandKitForm } from "./BrandKitForm";
import { DeleteKitDialog } from "./DeleteKitDialog";
import { LogoSlot } from "./LogoSlot";
import { useBrandKitActions, useBrandKits, type LogoKind } from "./useBrandKits";

const LOGO_KINDS: readonly LogoKind[] = ["primary", "light", "icon"];

function BackLink() {
  return (
    <p className="mb-2">
      <Link href="/brand-kits">Back to Brand Kits</Link>
    </p>
  );
}

export function NewBrandKitScreen() {
  const router = useRouter();
  const { create } = useBrandKitActions();
  return (
    <>
      <BackLink />
      <h1 className="mb-2">New Brand Kit</h1>
      <p className="mb-6">You can add logos after you create it.</p>
      <BrandKitForm
        submitLabel="Create"
        onSubmit={async (values) => {
          const kit = await create(values);
          router.push(`/brand-kits/${kit.id}?created=1`);
        }}
      />
    </>
  );
}

export function BrandKitEditor({ kitId, justCreated }: { kitId: string; justCreated: boolean }) {
  const router = useRouter();
  const kits = useBrandKits();
  const actions = useBrandKitActions();
  const [saved, setSaved] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const kit = kits.data?.find((item) => item.id === kitId);

  if (!kit) {
    return (
      <>
        <BackLink />
        <h1 className="mb-6">Brand Kit</h1>
        {kits.isError && !kits.data ? (
          <ErrorNotice error={kits.error} onRetry={() => void kits.refetch()} />
        ) : // A kit created a moment ago may not be in the list yet.
        kits.isFetching ? (
          <p role="status">Loading Brand Kit…</p>
        ) : (
          <p>This Brand Kit could not be found. It may have been deleted.</p>
        )}
      </>
    );
  }

  const notice = saved ? "Changes saved." : justCreated ? "Brand Kit created. Add your logos below." : "";

  return (
    <>
      <BackLink />
      <h1 dir="auto" className="mb-6">
        {kit.name}
      </h1>
      <p
        role="status"
        className="mb-6 w-fit rounded-lg bg-success-bg px-4 py-3 text-success empty:hidden"
      >
        {notice}
      </p>

      <section aria-labelledby="logos-title" className="mb-8 max-w-3xl">
        <h2 id="logos-title" className="mb-1">
          Logos
        </h2>
        <p className="mb-4 text-sm text-ink-soft">
          PNG, JPEG or WebP, up to 5 MB and 4096 by 4096 pixels.
        </p>
        <div className="grid gap-6 sm:grid-cols-3">
          {LOGO_KINDS.map((kind) => (
            <LogoSlot
              key={kind}
              kind={kind}
              kitName={kit.name}
              logo={kit.logos.find((logo) => logo.kind === kind)}
              onUpload={(file) => actions.saveLogo(kit.id, kind, file)}
              onRemove={() => actions.removeLogo(kit.id, kind)}
              onLinkExpired={() => void kits.refetch()}
            />
          ))}
        </div>
      </section>

      <div className="max-w-3xl border-t border-line pt-6">
        <BrandKitForm
          kit={kit}
          submitLabel="Save changes"
          onSubmit={async (values) => {
            setSaved(false);
            await actions.update(kit.id, values);
            setSaved(true);
          }}
        />
      </div>

      <div className="mt-8 max-w-3xl border-t border-line pt-6">
        <button type="button" className="btn-danger" onClick={() => setDeleting(true)}>
          Delete Brand Kit
        </button>
      </div>
      {deleting && (
        <DeleteKitDialog
          name={kit.name}
          onConfirm={async () => {
            await actions.remove(kit.id);
            router.push("/brand-kits");
          }}
          onClose={() => setDeleting(false)}
        />
      )}
    </>
  );
}
