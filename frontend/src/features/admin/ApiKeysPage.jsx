// -----------------------------------------------------------------------------
// API keys: let the shop's server send sales to ReferrAI. A key can do nothing
// else. The full key is shown once, right after it is created. To replace a
// key, create a new one, switch the shop over, then revoke the old one.
// -----------------------------------------------------------------------------

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { ConfirmDialog } from '@/components/app/ConfirmDialog'
import { CopyButton } from '@/components/app/CopyButton'
import { PageHeader } from '@/components/app/PageHeader'
import { EmptyState, ErrorState, LoadingRows } from '@/components/app/States'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter } from '@/components/ui/dialog'
import { Field } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Panel } from '@/components/ui/panel'
import { Pill } from '@/components/ui/pill'
import { Spinner } from '@/components/ui/spinner'
import { Table, TableWrap, Td, Th, THead, Tr } from '@/components/ui/table'
import { errorMessage } from '@/lib/api'
import { adminApi } from '@/lib/endpoints'
import { dateTime } from '@/lib/format'

function NewKeyDialog({ onClose }) {
  const qc = useQueryClient()
  const [name, setName] = useState('')
  const create = useMutation({
    mutationFn: () => adminApi.createApiKey(name.trim()),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['api-keys'] }),
  })

  if (create.data) {
    return (
      // Closing loses the key for good, so only the button closes this step.
      <Dialog open>
        <DialogContent wide hideClose title="Copy your API key" description="This is the only time the full key is shown.">
          <div className="flex items-center gap-2 rounded-[8px] border border-line bg-canvas p-3">
            <code className="min-w-0 flex-1 text-caption break-all">{create.data.key}</code>
            <CopyButton text={create.data.key} label="Copy key" variant="secondary" />
          </div>
          <p className="mt-3 text-caption text-muted-text">
            Store it as a secret on the shop&apos;s server. Never put it in a web page or app, where customers could read it.
          </p>
          <DialogFooter>
            <Button onClick={onClose}>I&apos;ve saved the key</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    )
  }

  return (
    <Dialog open onOpenChange={(v) => !v && onClose()}>
      <DialogContent title="New API key" description="The shop's server uses it to send sales. It can't do anything else.">
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (name.trim()) create.mutate()
          }}
          className="space-y-4"
        >
          <Field label="Name" helper="Where the key will be used, such as “Online shop”.">
            {(p) => <Input {...p} value={name} onChange={(e) => setName(e.target.value)} maxLength={100} autoFocus />}
          </Field>
          {create.isError && <Alert variant="error">{errorMessage(create.error)}</Alert>}
          <DialogFooter>
            <Button type="button" variant="secondary" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={!name.trim() || create.isPending}>
              {create.isPending && <Spinner />}
              Create key
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export default function ApiKeysPage() {
  const qc = useQueryClient()
  const keys = useQuery({ queryKey: ['api-keys'], queryFn: adminApi.apiKeys })
  const [creating, setCreating] = useState(false)
  const [revoking, setRevoking] = useState(null)

  async function revoke() {
    await adminApi.revokeApiKey(revoking.id)
    qc.invalidateQueries({ queryKey: ['api-keys'] })
    toast.success(`${revoking.name} revoked.`)
  }

  const newButton = (
    <Button onClick={() => setCreating(true)}>
      <Plus />
      New key
    </Button>
  )

  return (
    <>
      <PageHeader title="API keys" description="Let your shop's server send sales to ReferrAI automatically." actions={newButton} />
      <Panel>
        {keys.isLoading ? (
          <LoadingRows rows={3} />
        ) : keys.isError ? (
          <ErrorState error={keys.error} onRetry={keys.refetch} />
        ) : !keys.data.length ? (
          <EmptyState title="No API keys yet">Create one to connect your shop.</EmptyState>
        ) : (
          <TableWrap>
            <Table>
              <THead>
                <tr>
                  <Th>Name</Th>
                  <Th>Key starts with</Th>
                  <Th>Created</Th>
                  <Th>Last used</Th>
                  <Th>Status</Th>
                  <Th>
                    <span className="sr-only">Actions</span>
                  </Th>
                </tr>
              </THead>
              <tbody>
                {keys.data.map((k) => (
                  <Tr key={k.id}>
                    <Td className="font-semibold text-ink">{k.name}</Td>
                    <Td>
                      <code className="text-caption">rai_{k.key_prefix}</code>
                    </Td>
                    <Td className="whitespace-nowrap">{dateTime(k.created_at)}</Td>
                    <Td className="whitespace-nowrap">{k.last_used_at ? dateTime(k.last_used_at) : 'Never'}</Td>
                    <Td>{k.revoked_at ? <Pill tone="grey">Revoked</Pill> : <Pill tone="jade">Active</Pill>}</Td>
                    <Td className="text-right">
                      {!k.revoked_at && (
                        <Button size="sm" variant="ghost" className="text-rose" onClick={() => setRevoking(k)}>
                          Revoke
                        </Button>
                      )}
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          </TableWrap>
        )}
      </Panel>

      {creating && <NewKeyDialog onClose={() => setCreating(false)} />}
      {revoking && (
        <ConfirmDialog
          open
          onOpenChange={(v) => !v && setRevoking(null)}
          title={`Revoke ${revoking.name}?`}
          description="Sales sent with this key will be refused straight away. This can't be undone."
          confirmLabel="Revoke key"
          destructive
          onConfirm={revoke}
        />
      )}
    </>
  )
}
