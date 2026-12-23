import { initials, type Contact } from "../api";

/** A contact's photo, or their initials on a colored circle. */
export function Avatar({ contact, size = 40 }: { contact: Pick<Contact, "name" | "photo"> & { linked?: Contact["linked"] }; size?: number }) {
  const photo = contact.photo || contact.linked?.photo;
  if (photo) return <img className="avatar" src={photo} alt="" width={size} height={size} />;
  return (
    <span className="avatar initials" style={{ width: size, height: size, fontSize: size * 0.4 }} aria-hidden>
      {initials(contact.name)}
    </span>
  );
}

/** "Designer at Acme · sam@example.com": the first role and the first email or phone. */
export function subtitle(c: Contact): string {
  const org = c.fields.find((f) => f.kind === "org");
  const reach = c.fields.find((f) => f.kind === "email") ?? c.fields.find((f) => f.kind === "phone");
  const parts = [org ? (org.label ? `${org.label} at ${org.value}` : org.value) : "", reach?.value ?? ""];
  return parts.filter(Boolean).join(" · ");
}

/** Shrink a picked image to at most 256px a side, as a JPEG data URL small enough to store. */
export function resizePhoto(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      const scale = Math.min(1, 256 / Math.max(img.width, img.height));
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(img.width * scale);
      canvas.height = Math.round(img.height * scale);
      canvas.getContext("2d")!.drawImage(img, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(url);
      resolve(canvas.toDataURL("image/jpeg", 0.85));
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("That file isn't a picture this browser can read."));
    };
    img.src = url;
  });
}
