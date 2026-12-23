// -----------------------------------------------------------------------------
// Sale decisions: every sale sent to ReferrAI and why it was paid or refused.
// Search by order number to settle a commission dispute. Rows are read-only;
// expand one to see what was submitted and the rule in force at the time.
// -----------------------------------------------------------------------------

import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { ChevronDown } from 'lucide-react'
import { Fragment, useState } from 'react'

import { PageHeader } from '@/components/app/PageHeader'
import { Pagination } from '@/components/app/Pagination'
import { SearchInput } from '@/components/app/SearchInput'
import { EmptyState, ErrorState, LoadingRows } from '@/components/app/States'
import { Panel } from '@/components/ui/panel'
import { Pill } from '@/components/ui/pill'
import { Select } from '@/components/ui/select'
import { Table, TableMessage, TableWrap, Td, Th, THead, Tr } from '@/components/ui/table'
import { adminApi } from '@/lib/endpoints'
import { dateTime, humanize, money } from '@/lib/format'
import { cn } from '@/lib/utils'

const LIMIT = 30

const OUTCOMES = {
  accepted: ['Paid', 'jade'],
  held: ['Held for review', 'amber'],
  duplicate: ['Duplicate', 'grey'],
  rejected: ['Refused', 'rose'],
}

const REASONS = {
  duplicate_order: 'This order was already recorded',
  code_not_found: 'The referral code was not found, is inactive or belongs to another partner',
  no_click_or_code: 'No click ID or referral code was sent',
  partner_inactive: 'The partner is not active',
  partner_not_found: 'The partner was not found',
  currency_not_supported: 'The order was in another currency',
  click_not_eligible: 'No click could be credited',
}

const CLICK_REASONS = {
  unknown_click: 'not found',
  outside_window: 'too old',
  already_credited: 'already used by another sale',
}

function outcomeOf(d) {
  // The commission can change after the sale was accepted or held.
  if (d.commission_status === 'reversed') return ['Reversed', 'rose']
  if (d.commission_status === 'rejected') return ['Rejected after review', 'rose']
  if (d.outcome === 'held' && d.commission_status === 'approved') return ['Paid after review', 'jade']
  return OUTCOMES[d.outcome] || [humanize(d.outcome), 'grey']
}

function why(d) {
  if (d.conversion_id) {
    const evidence = d.chosen_click_id ? 'a click' : `code ${d.submitted_code}`
    const commission = money(d.commission_amount)
    if (d.commission_status === 'pending') return `${commission} for ${d.partner_name} by ${evidence}, waiting for approval under Commissions`
    if (d.commission_status === 'rejected') return `Large order for ${d.partner_name} by ${evidence}; nothing was paid`
    return `${commission} to ${d.partner_name}, credited by ${evidence}`
  }
  return REASONS[d.reason] || humanize(d.reason)
}

// Refused sales can be in another currency, so never show those with a dollar sign.
function orderValue(d) {
  return !d.currency || d.currency === 'USD' ? money(d.conversion_value) : `${d.conversion_value} ${d.currency}`
}

function clickResult(d, id) {
  if (id === d.chosen_click_id) return 'credited'
  if (d.click_reasons?.[id]) return CLICK_REASONS[d.click_reasons[id]] || humanize(d.click_reasons[id])
  return d.conversion_id ? 'not chosen' : 'not checked'
}

function Details({ d }) {
  const rows = [
    ['Referral code', d.submitted_code || '—'],
    ['Rule', `${d.attribution_model === 'first_click' ? 'First click' : 'Last click'} within ${d.window_days} days`],
    ['Submitted by', d.submitted_by || 'System'],
  ]
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <dl className="space-y-1 text-caption">
        {rows.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-4">
            <dt className="text-muted-text">{k}</dt>
            <dd className="text-right font-medium break-all">{v}</dd>
          </div>
        ))}
      </dl>
      <div className="text-caption">
        <div className="mb-1 text-muted-text">Click IDs sent</div>
        {d.submitted_click_ids.length ? (
          <ul className="space-y-1">
            {d.submitted_click_ids.map((id) => (
              <li key={id} className="break-all">
                <span className="tabular">{id}</span> <span className="font-medium">({clickResult(d, id)})</span>
              </li>
            ))}
          </ul>
        ) : (
          'None'
        )}
      </div>
    </div>
  )
}

export default function SaleDecisionsPage() {
  const [search, setSearch] = useState('')
  const [outcome, setOutcome] = useState('')
  const [offset, setOffset] = useState(0)
  const [open, setOpen] = useState(null)
  const params = { search: search.trim(), outcome, limit: LIMIT, offset }
  const page = useQuery({ queryKey: ['sale-decisions', params], queryFn: () => adminApi.saleDecisions(params), placeholderData: keepPreviousData })
  const reset = () => setOffset(0)

  return (
    <>
      <PageHeader title="Sale decisions" description="Every sale sent to ReferrAI, and why it was paid or refused. Entries can't be edited." />
      <Panel>
        <div className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-3">
          <SearchInput
            value={search}
            onChange={(v) => {
              setSearch(v)
              reset()
            }}
            placeholder="Search order ID"
            className="sm:w-72"
          />
          <Select aria-label="Result" value={outcome} onChange={(e) => (setOutcome(e.target.value), reset())} className="w-40">
            <option value="">All results</option>
            <option value="accepted">Accepted</option>
            <option value="held">Held</option>
            <option value="rejected">Refused</option>
            <option value="duplicate">Duplicate</option>
          </Select>
        </div>
        {page.isLoading ? (
          <LoadingRows rows={8} />
        ) : page.isError ? (
          <ErrorState error={page.error} onRetry={page.refetch} />
        ) : !page.data.total && !search && !outcome ? (
          <EmptyState title="No sales yet">Sales appear here as soon as they are sent, including refused ones.</EmptyState>
        ) : (
          <>
            <TableWrap className={cn(page.isFetching && 'opacity-70')}>
              <Table>
                <THead>
                  <tr>
                    <Th>When</Th>
                    <Th>Order ID</Th>
                    <Th className="text-right">Order value</Th>
                    <Th>Result</Th>
                    <Th>
                      <span className="sr-only">Details</span>
                    </Th>
                  </tr>
                </THead>
                <tbody>
                  {!page.data.items.length && <TableMessage colSpan={5}>No sales match these filters.</TableMessage>}
                  {page.data.items.map((d) => {
                    const [label, tone] = outcomeOf(d)
                    const expanded = open === d.id
                    return (
                      <Fragment key={d.id}>
                        <Tr onClick={() => setOpen(expanded ? null : d.id)} aria-expanded={expanded}>
                          <Td className="whitespace-nowrap">{dateTime(d.created_at)}</Td>
                          <Td className="break-all">{d.external_reference}</Td>
                          <Td className="tabular text-right whitespace-nowrap">{orderValue(d)}</Td>
                          <Td className="min-w-72">
                            <Pill tone={tone} className="mb-1">
                              {label}
                            </Pill>
                            <div className="text-caption text-text">{why(d)}</div>
                          </Td>
                          <Td className="w-10 text-right">
                            <ChevronDown className={cn('inline size-4 text-muted-text transition-transform', expanded && 'rotate-180')} aria-hidden />
                          </Td>
                        </Tr>
                        {expanded && (
                          <tr className="border-b border-line bg-canvas/50">
                            <td colSpan={5} className="px-4 py-4">
                              <Details d={d} />
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    )
                  })}
                </tbody>
              </Table>
            </TableWrap>
            <Pagination offset={offset} limit={LIMIT} total={page.data.total} onChange={setOffset} noun="sales" />
          </>
        )}
      </Panel>
    </>
  )
}
