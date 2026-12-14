/**
 * Send a batch announcement (in-app + push notification) to the applicants
 * an admin ticked in the pra-seleksi table — e.g. a WhatsApp group invite
 * link for everyone who passed.
 */

import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { IconBrandWhatsapp, IconSend } from "@tabler/icons-react";

import { createBatchAnnouncement } from "@/api/batches";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { toast } from "@/lib/toast";
import type { JobApplication } from "@/types/job-applications";

const MAX_RECIPIENTS = 500;

const WHATSAPP_TEMPLATE = {
  title: "Undangan Grup WhatsApp",
  body:
    "Selamat, Anda lulus pra-seleksi. Silakan bergabung ke grup WhatsApp " +
    "melalui link di bawah ini untuk informasi tahap selanjutnya.",
};

function isHttpUrl(value: string): boolean {
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:";
  } catch {
    return false;
  }
}

interface BatchSendMessageDialogProps {
  batchId: number;
  /** Applications the admin selected; each one's applicant gets the message. */
  recipients: JobApplication[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSent?: () => void;
  /** Prefill title/message for a WhatsApp group invite. */
  useWhatsappTemplate?: boolean;
}

export function BatchSendMessageDialog(props: BatchSendMessageDialogProps) {
  const { open, onOpenChange } = props;
  const [sending, setSending] = useState(false);
  return (
    <Dialog open={open} onOpenChange={(o) => !sending && onOpenChange(o)}>
      <DialogContent className="sm:max-w-lg">
        {/* Mounted only while open, so every opening starts from a fresh form. */}
        {open && <SendMessageForm {...props} onSendingChange={setSending} />}
      </DialogContent>
    </Dialog>
  );
}

function SendMessageForm({
  batchId,
  recipients,
  onOpenChange,
  onSent,
  useWhatsappTemplate = false,
  onSendingChange,
}: BatchSendMessageDialogProps & {
  onSendingChange: (sending: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState(
    useWhatsappTemplate ? WHATSAPP_TEMPLATE.title : "",
  );
  const [body, setBody] = useState(
    useWhatsappTemplate ? WHATSAPP_TEMPLATE.body : "",
  );
  const [link, setLink] = useState("");

  const trimmedLink = link.trim();
  const linkInvalid = trimmedLink !== "" && !isHttpUrl(trimmedLink);
  const linkNotWhatsapp =
    trimmedLink !== "" &&
    !linkInvalid &&
    !/^https:\/\/chat\.whatsapp\.com\//i.test(trimmedLink);
  const tooMany = recipients.length > MAX_RECIPIENTS;

  const fullBody = useMemo(() => {
    const parts = [body.trim(), trimmedLink].filter(Boolean);
    return parts.join("\n\n");
  }, [body, trimmedLink]);

  const canSend =
    recipients.length > 0 &&
    !tooMany &&
    title.trim() !== "" &&
    fullBody !== "" &&
    !linkInvalid;

  const send = useMutation({
    onMutate: () => onSendingChange(true),
    onSettled: () => onSendingChange(false),
    mutationFn: () =>
      createBatchAnnouncement(batchId, {
        title: title.trim(),
        body: fullBody,
        recipient_config: {
          selection_type: "applications",
          application_ids: recipients.map((a) => a.id),
        },
      }),
    onSuccess: (res) => {
      void queryClient.invalidateQueries({
        queryKey: ["batch-announcements", batchId],
      });
      toast.success("Pesan terkirim", res.detail ?? "Pesan berhasil dikirim.");
      onOpenChange(false);
      onSent?.();
    },
    onError: (err: unknown) => {
      const detail = (err as { response?: { data?: { detail?: string } } })
        ?.response?.data?.detail;
      toast.error("Gagal mengirim pesan.", detail ?? "Coba lagi.");
    },
  });

  const previewNames = recipients
    .slice(0, 5)
    .map((a) => a.applicant_name || a.applicant_email);
  const moreCount = recipients.length - previewNames.length;

  return (
    <>
      <DialogHeader>
        <DialogTitle>Kirim Pesan ke Pelamar Terpilih</DialogTitle>
        <DialogDescription>
          <span className="font-medium text-foreground">
            {recipients.length} pelamar
          </span>{" "}
          akan menerima notifikasi di aplikasi (push &amp; kotak masuk). Pesan
          juga tampil di halaman lamaran mereka.
        </DialogDescription>
      </DialogHeader>

      <div className="flex flex-col gap-4">
        <p className="rounded-md border bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
          {previewNames.join(", ")}
          {moreCount > 0 ? `, dan ${moreCount} lainnya` : ""}
        </p>
        {tooMany && (
          <p className="text-sm text-destructive">
            Maksimal {MAX_RECIPIENTS} pelamar per pesan. Kurangi pilihan Anda.
          </p>
        )}

        <div className="flex flex-col gap-1.5">
          <Label htmlFor="send-msg-title">Judul</Label>
          <Input
            id="send-msg-title"
            maxLength={200}
            placeholder="Mis. Undangan Grup WhatsApp"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </div>

        <div className="flex flex-col gap-1.5">
          <Label htmlFor="send-msg-body">Pesan</Label>
          <Textarea
            id="send-msg-body"
            rows={4}
            placeholder="Isi pesan untuk pelamar..."
            value={body}
            onChange={(e) => setBody(e.target.value)}
          />
        </div>

        <div className="flex flex-col gap-1.5">
          <Label htmlFor="send-msg-link" className="flex items-center gap-1.5">
            <IconBrandWhatsapp className="size-4 text-green-600" />
            Link grup WhatsApp{" "}
            <span className="font-normal text-muted-foreground">
              (opsional)
            </span>
          </Label>
          <Input
            id="send-msg-link"
            type="url"
            inputMode="url"
            placeholder="https://chat.whatsapp.com/..."
            value={link}
            onChange={(e) => setLink(e.target.value)}
            aria-invalid={linkInvalid}
          />
          {linkInvalid ? (
            <p className="text-xs text-destructive">
              Link harus diawali https:// (salin langsung dari WhatsApp).
            </p>
          ) : linkNotWhatsapp ? (
            <p className="text-xs text-amber-600">
              Ini bukan link undangan grup WhatsApp (chat.whatsapp.com). Tetap
              bisa dikirim.
            </p>
          ) : (
            <p className="text-xs text-muted-foreground">
              Ditambahkan di akhir pesan dan bisa diketuk pelamar di aplikasi.
            </p>
          )}
        </div>
      </div>

      <DialogFooter>
        <Button
          type="button"
          variant="outline"
          className="cursor-pointer"
          disabled={send.isPending}
          onClick={() => onOpenChange(false)}
        >
          Batal
        </Button>
        <Button
          type="button"
          className="cursor-pointer"
          disabled={!canSend || send.isPending}
          onClick={() => send.mutate()}
        >
          <IconSend className="mr-1 size-4" />
          {send.isPending
            ? "Mengirim..."
            : `Kirim ke ${recipients.length} pelamar`}
        </Button>
      </DialogFooter>
    </>
  );
}
