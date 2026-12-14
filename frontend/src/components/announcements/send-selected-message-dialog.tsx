/**
 * Send an announcement (in-app + push notification) to the applicants an admin
 * ticked in a table — e.g. a WhatsApp group invite link for everyone who
 * passed pra-seleksi or was accepted at interview.
 *
 * Posts a batch or interview-cohort announcement with
 * recipient_config { selection_type: "applications" }, so the message also
 * stays visible on each recipient's application page in the app.
 */

import { useMemo, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { IconBrandWhatsapp, IconSend } from "@tabler/icons-react"

import { createBatchAnnouncement } from "@/api/batches"
import { createCohortAnnouncement } from "@/api/interview-cohorts"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { toast } from "@/lib/toast"

const MAX_RECIPIENTS = 500

export type SendMessageTarget =
  | { kind: "batch"; batchId: number }
  | { kind: "cohort"; cohortId: number }

export interface SendMessageRecipient {
  /** JobApplication id */
  id: number
  name: string
}

/** Prefilled WhatsApp group invite text, per stage. */
const WHATSAPP_TEMPLATES = {
  pra_seleksi_passed: {
    title: "Undangan Grup WhatsApp",
    body:
      "Selamat, Anda lulus pra-seleksi. Silakan bergabung ke grup WhatsApp " +
      "melalui link di bawah ini untuk informasi tahap selanjutnya.",
  },
  interview_diterima: {
    title: "Undangan Grup WhatsApp",
    body:
      "Selamat, Anda diterima pada tahap interview. Silakan bergabung ke grup " +
      "WhatsApp melalui link di bawah ini untuk informasi tahap selanjutnya.",
  },
} as const

export type SendMessageTemplateName = keyof typeof WHATSAPP_TEMPLATES

function isHttpUrl(value: string): boolean {
  try {
    const url = new URL(value)
    return url.protocol === "https:" || url.protocol === "http:"
  } catch {
    return false
  }
}

interface SendSelectedMessageDialogProps {
  target: SendMessageTarget
  /** Applications the admin selected; each one's applicant gets the message. */
  recipients: SendMessageRecipient[]
  open: boolean
  onOpenChange: (open: boolean) => void
  onSent?: () => void
  /** Prefill title/message with a WhatsApp group invite for this stage. */
  template?: SendMessageTemplateName
}

export function SendSelectedMessageDialog(props: SendSelectedMessageDialogProps) {
  const { open, onOpenChange } = props
  const [sending, setSending] = useState(false)
  return (
    <Dialog open={open} onOpenChange={(o) => !sending && onOpenChange(o)}>
      <DialogContent className="sm:max-w-lg">
        {/* Mounted only while open, so every opening starts from a fresh form. */}
        {open && <SendMessageForm {...props} onSendingChange={setSending} />}
      </DialogContent>
    </Dialog>
  )
}

function SendMessageForm({
  target,
  recipients,
  onOpenChange,
  onSent,
  template,
  onSendingChange,
}: SendSelectedMessageDialogProps & { onSendingChange: (sending: boolean) => void }) {
  const queryClient = useQueryClient()
  const preset = template ? WHATSAPP_TEMPLATES[template] : undefined
  const [title, setTitle] = useState<string>(preset?.title ?? "")
  const [body, setBody] = useState<string>(preset?.body ?? "")
  const [link, setLink] = useState("")

  const trimmedLink = link.trim()
  const linkInvalid = trimmedLink !== "" && !isHttpUrl(trimmedLink)
  const linkNotWhatsapp =
    trimmedLink !== "" && !linkInvalid && !/^https:\/\/chat\.whatsapp\.com\//i.test(trimmedLink)
  const tooMany = recipients.length > MAX_RECIPIENTS

  const fullBody = useMemo(
    () => [body.trim(), trimmedLink].filter(Boolean).join("\n\n"),
    [body, trimmedLink]
  )

  const canSend =
    recipients.length > 0 && !tooMany && title.trim() !== "" && fullBody !== "" && !linkInvalid

  const send = useMutation({
    onMutate: () => onSendingChange(true),
    onSettled: () => onSendingChange(false),
    mutationFn: (): Promise<{ detail?: string }> => {
      const input = {
        title: title.trim(),
        body: fullBody,
        recipient_config: {
          selection_type: "applications" as const,
          application_ids: recipients.map((r) => r.id),
        },
      }
      return target.kind === "batch"
        ? createBatchAnnouncement(target.batchId, input)
        : createCohortAnnouncement(target.cohortId, input)
    },
    onSuccess: (res) => {
      void queryClient.invalidateQueries({
        queryKey:
          target.kind === "batch"
            ? ["batch-announcements", target.batchId]
            : ["cohort-announcements", target.cohortId],
      })
      toast.success("Pesan terkirim", res.detail ?? "Pesan berhasil dikirim.")
      onOpenChange(false)
      onSent?.()
    },
    onError: (err: unknown) => {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data
        ?.detail
      toast.error("Gagal mengirim pesan.", detail ?? "Coba lagi.")
    },
  })

  const previewNames = recipients.slice(0, 5).map((r) => r.name)
  const moreCount = recipients.length - previewNames.length

  return (
    <>
      <DialogHeader>
        <DialogTitle>Kirim Pesan ke Pelamar Terpilih</DialogTitle>
        <DialogDescription>
          <span className="font-medium text-foreground">{recipients.length} pelamar</span> akan
          menerima notifikasi di aplikasi (push &amp; kotak masuk). Pesan juga tampil di halaman
          lamaran mereka.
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
            Link grup WhatsApp <span className="font-normal text-muted-foreground">(opsional)</span>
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
              Ini bukan link undangan grup WhatsApp (chat.whatsapp.com). Tetap bisa dikirim.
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
          {send.isPending ? "Mengirim..." : `Kirim ke ${recipients.length} pelamar`}
        </Button>
      </DialogFooter>
    </>
  )
}
