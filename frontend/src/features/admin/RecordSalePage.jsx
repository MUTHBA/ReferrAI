// -----------------------------------------------------------------------------
// Record a sale manually (the shop can also send sales to the API). A sale needs
// evidence of the referral: the partner's code or a tracked click ID. Recording
// calculates the commission at the partner's tier rate, credits the
// wallet and checks for a tier upgrade — all in one step. The AI quality
// score follows a few seconds later.
// -----------------------------------------------------------------------------

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronDown, CirclePlus } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'

import { PageHeader } from '@/components/app/PageHeader'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Field } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Panel, PanelBody, PanelHeader } from '@/components/ui/panel'
import { Select } from '@/components/ui/select'
import { Spinner } from '@/components/ui/spinner'
import { errorMessage } from '@/lib/api'
import { adminApi } from '@/lib/endpoints'
import { money, rateLabel, toNumber } from '@/lib/format'

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

function commissionFor(type, rate, value) {
  if (value === null || rate === null) return null
  return type === 'fixed' ? rate : Math.round(value * rate * 100) / 100
}

export default function RecordSalePage() {
  const qc = useQueryClient()
  const partners = useQuery({ queryKey: ['partners'], queryFn: () => adminApi.partners() })
  const tiers = useQuery({ queryKey: ['tiers'], queryFn: adminApi.tiers })
  const settings = useQuery({ queryKey: ['settings'], queryFn: adminApi.settings })
  const [form, setForm] = useState({ partner_id: '', external_reference: '', conversion_value: '', referral_code: '', click_id: '' })
  const [advanced, setAdvanced] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [done, setDone] = useState(null)
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))

  const setting = (key) => settings.data?.find((s) => s.key === key)?.value
  const active = (partners.data || []).filter((p) => p.status === 'active').sort((a, b) => a.name.localeCompare(b.name))
  const partner = active.find((p) => p.id === form.partner_id)
  const tier = tiers.data?.find((t) => t.id === partner?.tier_id)
  const value = toNumber(form.conversion_value)
  const preview = useMemo(() => {
    if (!partner) return null
    if (tier && tier.commission_type !== 'tier_based') {
      return { label: `${tier.name} · ${rateLabel(tier.commission_type, tier.commission_value)}`, amount: commissionFor(tier.commission_type, toNumber(tier.commission_value), value) }
    }
    if (tier) return { label: `${tier.name} · ${rateLabel('percentage', tier.commission_value)}`, amount: commissionFor('percentage', toNumber(tier.commission_value), value) }
    const type = setting('commission.default_type')
    const rate = type === 'fixed' ? toNumber(setting('commission.default_fixed_amount')) : toNumber(setting('commission.default_percentage'))
    return { label: `Default · ${rateLabel(type, rate)}`, amount: commissionFor(type, rate, value) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [partner, tier, value, settings.data])

  const valueProblem = form.conversion_value && (value === null || value <= 0 || !/^\d+(\.\d{1,2})?$/.test(form.conversion_value.trim()))
  const clickProblem = form.click_id && !UUID.test(form.click_id.trim())
  const hasEvidence = form.referral_code.trim() || form.click_id.trim()
  const canSubmit = partner && hasEvidence && form.external_reference.trim() && value > 0 && !valueProblem && !clickProblem

  async function submit(e) {
    e.preventDefault()
    if (!canSubmit) return
    setBusy(true)
    setError(null)
    setDone(null)
    try {
      const conv = await adminApi.recordSale({
        external_reference: form.external_reference.trim(),
        conversion_value: form.conversion_value.trim(),
        referral_code: form.referral_code.trim() || null,
        click_id: form.click_id.trim() || null,
      })
      // The server derives the partner from the code or click, so show who was really credited.
      const credited = (partners.data || []).find((p) => p.id === conv.partner_id)
      const rows = await adminApi.partnerConversions(conv.partner_id, { limit: 5 }).catch(() => [])
      const row = rows.find((r) => r.id === conv.id)
      setDone({ partner: credited?.name || 'the partner', partnerId: conv.partner_id, commission: row?.commission_amount, held: row?.commission_status === 'pending', method: conv.attribution_method })
      setForm((f) => ({ ...f, external_reference: '', conversion_value: '', referral_code: '', click_id: '' }))
      for (const key of ['partners', 'admin-dashboard', 'commissions', 'partner']) qc.invalidateQueries({ queryKey: [key] })
    } catch (err) {
      setError(
        err.response?.status === 409 && /already/i.test(err.response?.data?.detail || '')
          ? 'This order ID was already recorded.'
          : errorMessage(err),
      )
    } finally {
      setBusy(false)
    }
  }

  const reviewAbove = toNumber(setting('referral.review_above_value')) || 0
  const willBeHeld = reviewAbove > 0 && value > reviewAbove
  const windowDays = setting('referral.attribution_window_days') ?? 30

  return (
    <>
      <PageHeader title="Record a sale" description="Use this to record a sale manually. Your shop can also send sales to the API." />
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Panel>
          <PanelBody>
            <form onSubmit={submit} className="space-y-4" noValidate>
              {done && (
                <Alert variant="success">
                  Sale recorded.{' '}
                  {done.held
                    ? `The order is unusually large, so ${money(done.commission)} commission for ${done.partner} is held until you approve it under Commissions.`
                    : done.commission
                      ? `Commission ${money(done.commission)} credited to ${done.partner}.`
                      : `Credited to ${done.partner}.`}{' '}
                  {done.method === 'click' ? 'Linked to the click.' : 'Linked to their referral code.'} The quality score
                  appears in a few seconds.{' '}
                  <Link to={`/admin/partners/${done.partnerId}`} className="font-semibold underline">
                    View partner
                  </Link>
                </Alert>
              )}
              {error && <Alert variant="error">{error}</Alert>}
              <Field label="Partner" helper={partners.data && !active.length ? 'There are no active partners.' : 'Only active partners can be credited.'}>
                {(p) => (
                  <Select {...p} value={form.partner_id} onChange={set('partner_id')} disabled={partners.isLoading}>
                    <option value="">{partners.isLoading ? 'Loading partners…' : 'Choose a partner…'}</option>
                    {active.map((x) => (
                      <option key={x.id} value={x.id}>
                        {x.name} · {x.email}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Order ID" helper="Your shop's order number. Each order can be recorded once.">
                  {(p) => <Input {...p} value={form.external_reference} onChange={set('external_reference')} placeholder="demo-order-2042" maxLength={255} />}
                </Field>
                <Field label="Order value ($)" error={valueProblem ? 'Enter an amount above 0 with at most two decimals.' : null}>
                  {(p) => <Input {...p} inputMode="decimal" value={form.conversion_value} onChange={set('conversion_value')} placeholder="200.00" />}
                </Field>
              </div>
              <Field label="Referral code" helper="The partner code the customer used at checkout. If you have a click ID instead, enter it under Advanced.">
                {(p) => <Input {...p} value={form.referral_code} onChange={(e) => setForm((f) => ({ ...f, referral_code: e.target.value.toUpperCase() }))} placeholder="K7Q2X9PA" />}
              </Field>
              <div>
                <button
                  type="button"
                  onClick={() => setAdvanced((v) => !v)}
                  className="inline-flex items-center gap-1 text-caption font-medium text-muted-text hover:text-ink"
                  aria-expanded={advanced}
                >
                  <ChevronDown className={`size-4 transition-transform ${advanced ? 'rotate-180' : ''}`} aria-hidden />
                  Advanced
                </button>
              </div>
              {advanced && (
                <Field label="Click ID" helper={`Must be from the last ${windowDays} days and not used by another sale.`} error={clickProblem ? 'A click ID looks like 3f2b…-…; copy it exactly.' : null}>
                  {(p) => <Input {...p} value={form.click_id} onChange={set('click_id')} placeholder="00000000-0000-0000-0000-000000000000" />}
                </Field>
              )}
              <Button type="submit" className="w-full sm:w-auto" disabled={!canSubmit || busy}>
                {busy ? <Spinner /> : <CirclePlus />}
                Record sale
              </Button>
            </form>
          </PanelBody>
        </Panel>

        <Panel className="lg:sticky lg:top-20">
          <PanelHeader title="Preview" description="Calculated with the current settings." />
          <PanelBody className="space-y-4">
            <div className="rounded-[8px] border border-line p-4">
              <div className="text-caption text-muted-text">Commission</div>
              <div className="tabular mt-1 text-[28px] leading-9 font-semibold text-jade">
                {preview?.amount !== null && preview?.amount !== undefined ? money(preview.amount) : '—'}
              </div>
              <div className="mt-1 text-caption text-muted-text">{preview ? preview.label : 'Choose a partner to see their rate.'}</div>
              {willBeHeld && <div className="mt-2 text-caption text-amber">Orders above {money(reviewAbove)} are held for approval.</div>}
            </div>
            <div className="rounded-[8px] border border-line p-4">
              <div className="text-caption text-muted-text">Attribution</div>
              <div className="mt-1 text-body font-medium text-text">
                {form.click_id ? 'The click ID you entered' : form.referral_code ? `Code ${form.referral_code}` : 'Enter a code or click ID'}
              </div>
              <div className="mt-1 text-caption text-muted-text">Each click can earn one commission.</div>
            </div>
          </PanelBody>
        </Panel>
      </div>
    </>
  )
}
