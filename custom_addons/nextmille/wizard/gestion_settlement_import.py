import datetime
import re

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

MONTHS = {m: i for i, m in enumerate(
    ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'], start=1)}

# One load as copied from Amazon Relay (with or without the WhatsApp "[time] name:" prefix):
#   111669RPS  LOAD - COMPLETED  Dec 21 - Dec 22, 2026  SVA2->SVA2-SHUTTLE  0 MI
#   113YGXQ4T  Load - Completed Dec 21 - Dec 22, 2026  MKE1->MKE1-SHUTTLE  0.62 MI   (phone app)
#   $832.32
LOAD_RE = re.compile(r"""
    (?P<load>[A-Z0-9]{5,20})\s+
    LOAD\s*-\s*(?P<status>[A-Z]+(?:\ [A-Z]+)*)\s+
    (?P<m1>[A-Za-z]{3})[a-z]*\.?\s+(?P<d1>\d{1,2})(?:,\s*(?P<y1>\d{4}))?\s*-\s*
    (?P<m2>[A-Za-z]{3})[a-z]*\.?\s+(?P<d2>\d{1,2}),\s*(?P<y2>\d{4})\s+
    (?P<origin>\S+?)\s*->\s*(?P<dest>\S+)\s+
    (?:[\d.,]+\s*MI\s+)?
    \$\s*(?P<amount>\d[\d,]*(?:\.\d{1,2})?)
""", re.VERBOSE | re.IGNORECASE)


def _make_date(month, day, year):
    month_num = MONTHS.get(month[:3].lower())
    if not month_num:
        return None
    try:
        return datetime.date(int(year), month_num, int(day))
    except ValueError:
        return None


def parse_loads(text):
    """Return the loads found in the pasted text, as dicts, in the pasted order."""
    loads = []
    for match in LOAD_RE.finditer(text or ''):
        end_year = int(match['y2'])
        # "Dec 31 - Jan 1, 2027": the start date belongs to the previous year
        start_year = match['y1'] or (
            end_year - 1 if MONTHS.get(match['m1'][:3].lower(), 0) > MONTHS.get(match['m2'][:3].lower(), 0)
            else end_year)
        loads.append({
            'load_number': match['load'].upper(),
            'status': ' '.join(match['status'].split()).upper(),
            'pickup_location': match['origin'],
            'delivery_location': match['dest'],
            'pickup_date': _make_date(match['m1'], match['d1'], start_year),
            'delivery_date': _make_date(match['m2'], match['d2'], end_year),
            'amount': float(match['amount'].replace(',', '')),
        })
    return loads


class GestionSettlementImport(models.TransientModel):
    _name = 'gestion.settlement.import'
    _description = 'Import loads into a new settlement'

    # Checked in action_import, so "Preview" works before a driver is chosen
    driver_id = fields.Many2one('gestion.driver', string='Driver')
    payment_date = fields.Date(string='Payment Date', required=True, default=fields.Date.context_today)
    raw_text = fields.Text(string='Loads to import',
                           help='Paste the loads copied from Amazon Relay or from WhatsApp.')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    preview_html = fields.Html(string='Preview', compute='_compute_preview', sanitize=False)
    load_count = fields.Integer(compute='_compute_preview')
    total_amount = fields.Monetary(string='Total', compute='_compute_preview')

    def _analyse(self):
        """Split the pasted loads into (to_import, skipped) with a reason for each skipped load."""
        self.ensure_one()
        loads = parse_loads(self.raw_text)
        numbers = [load['load_number'] for load in loads]
        existing = {}
        if numbers:
            for line in self.env['gestion.settlement.line'].search([('load_number', 'in', numbers)]):
                existing.setdefault(line.load_number, line.settlement_id.name)
        to_import, skipped, seen = [], [], set()
        for load in loads:
            number = load['load_number']
            if number in seen:
                skipped.append((load, _('pasted twice')))
            elif number in existing:
                skipped.append((load, _('already in %s', existing[number])))
            elif load['status'] != 'COMPLETED':
                skipped.append((load, _('status %s', load['status'])))
            else:
                to_import.append(load)
            seen.add(number)
        return to_import, skipped

    @api.depends('raw_text')
    def _compute_preview(self):
        for wizard in self:
            to_import, skipped = wizard._analyse()
            wizard.load_count = len(to_import)
            wizard.total_amount = sum(load['amount'] for load in to_import)
            if not to_import and not skipped:
                wizard.preview_html = Markup('<p class="text-muted">%s</p>') % (
                    _('No load recognised yet: paste the text above.') if wizard.raw_text
                    else _('Paste the loads above to see them here.'))
                continue
            rows = Markup()
            for load, reason in [(load, None) for load in to_import] + skipped:
                rows += Markup(
                    '<tr class="%s"><td>%s</td><td>%s</td><td class="d-none d-md-table-cell">%s</td><td>%s</td>'
                    '<td class="d-none d-md-table-cell">%s</td>'
                    '<td class="text-end">%s</td><td>%s</td></tr>') % (
                    'text-decoration-line-through text-muted' if reason else '',
                    load['load_number'], load['pickup_location'],
                    load['pickup_date'] and load['pickup_date'].strftime('%m/%d/%Y') or '',
                    load['delivery_location'],
                    load['delivery_date'] and load['delivery_date'].strftime('%m/%d/%Y') or '',
                    '{:,.2f}'.format(load['amount']),
                    Markup('<span class="text-danger">%s</span>') % reason if reason else '✓')
            wizard.preview_html = Markup(
                '<div class="table-responsive"><table class="table table-sm"><thead><tr><th>%s</th><th>%s</th>'
                '<th class="d-none d-md-table-cell">%s</th><th>%s</th><th class="d-none d-md-table-cell">%s</th>'
                '<th class="text-end">%s</th><th></th></tr></thead><tbody>%s</tbody></table></div>') % (
                _('Load No.'), _('P/U'), _('P/U Date'), _('D/L'), _('D/L Date'), _('Amount'), rows)

    def action_preview(self):
        """Reopen the wizard so the preview is refreshed (useful on phones)."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Import Loads'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_import(self):
        self.ensure_one()
        if not self.driver_id:
            raise UserError(_('Choose the driver first.'))
        to_import, skipped = self._analyse()
        if not to_import:
            raise UserError(_('There is no new load to import.'))
        notes = None
        if skipped:
            notes = _('Skipped at import:') + '\n' + '\n'.join(
                '- %s (%s)' % (load['load_number'], reason) for load, reason in skipped)
        settlement = self.env['gestion.settlement'].create({
            'driver_id': self.driver_id.id,
            'payment_date': self.payment_date,
            'notes': notes,
            'line_ids': [(0, 0, {
                'load_number': load['load_number'],
                'pickup_location': load['pickup_location'],
                'pickup_date': load['pickup_date'],
                'delivery_location': load['delivery_location'],
                'delivery_date': load['delivery_date'],
                'driver_pay': load['amount'],
            }) for load in sorted(to_import, key=lambda l: (l['pickup_date'] or datetime.date.min,
                                                            l['load_number']))],
        })
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'gestion.settlement',
            'res_id': settlement.id,
            'view_mode': 'form',
            'target': 'current',
        }
