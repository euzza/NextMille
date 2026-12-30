import re

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

MANAGER_GROUP = 'nextmille.group_nextmille_manager'
# Fields that may still change once a settlement is paid
EDITABLE_WHEN_PAID = {'state', 'notes'}


class GestionSettlement(models.Model):
    _name = 'gestion.settlement'
    _description = 'Gestion Settlement'
    _order = 'payment_date desc, id desc'

    name = fields.Char(string='Number', required=True, copy=False, readonly=True, default='New')
    driver_id = fields.Many2one('gestion.driver', string='Driver', required=True)
    company_id = fields.Many2one('res.company', string='Company', required=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    payment_date = fields.Date(string='Payment Date', required=True, default=fields.Date.context_today)
    payment_mode = fields.Selection([
        ('ach', 'ACH'),
        ('check', 'Check'),
        ('wire', 'Wire Transfer'),
        ('cash', 'Cash'),
    ], string='Payment Mode', default='ach', required=True)
    contract_type = fields.Selection([
        ('1099', 'Contractor (1099)'),
        ('w2', 'Employee (W-2)'),
    ], string='Contract Type', default='1099', required=True)
    reference = fields.Char(string='Reference')
    line_ids = fields.One2many('gestion.settlement.line', 'settlement_id', string='Payments', copy=True)

    total_payments = fields.Monetary(string='Total Payments', compute='_compute_amounts', store=True)
    total_advances = fields.Monetary(string='Total Advance Payments', compute='_compute_amounts', store=True)
    payment_balance = fields.Monetary(string='Payment Balance', compute='_compute_amounts', store=True)

    settlement_fee = fields.Monetary(string='Settlement Fee', default=60.0)
    company_fee_percent = fields.Float(string='Company Fee (%)', default=10.0)
    company_fee = fields.Monetary(string='Company Fee', compute='_compute_amounts', store=True)
    total_deductions = fields.Monetary(string='Total Deductions', compute='_compute_amounts', store=True)

    net_amount = fields.Monetary(string='Total Payment Amount', compute='_compute_amounts', store=True)
    ytd_net = fields.Monetary(string='YTD Net', compute='_compute_ytd_net')

    state = fields.Selection([
        ('draft', 'Draft'),
        ('paid', 'Paid'),
    ], string='Status', default='draft', required=True)
    notes = fields.Text(string='Notes')

    _sql_constraints = [
        ('settlement_fee_positive', 'CHECK(settlement_fee >= 0)',
         'The settlement fee cannot be negative.'),
        ('company_fee_percent_range', 'CHECK(company_fee_percent >= 0 AND company_fee_percent <= 100)',
         'The company fee must be between 0 and 100%.'),
    ]

    def _check_company_allowed(self, vals):
        if vals.get('company_id') and not self.env.su and vals['company_id'] not in self.env.user.company_ids.ids:
            raise AccessError(_('You are not allowed to use this company.'))

    def _check_manager(self):
        if not self.env.su and not self.env.user.has_group(MANAGER_GROUP):
            raise AccessError(_('Only a Nextmille Manager can change the status of a settlement.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_company_allowed(vals)
            if vals.get('state', 'draft') != 'draft':
                self._check_manager()
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('gestion.settlement') or 'New'
        return super().create(vals_list)

    def write(self, vals):
        self._check_company_allowed(vals)
        if 'state' in vals:
            self._check_manager()
        if set(vals) - EDITABLE_WHEN_PAID and any(s.state == 'paid' for s in self):
            raise UserError(_('A paid settlement cannot be modified. Click its status to set it back to Draft first.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_paid(self):
        if any(s.state == 'paid' for s in self):
            raise UserError(_('A paid settlement cannot be deleted. Click its status to set it back to Draft first.'))

    def action_mark_paid(self):
        self.filtered(lambda s: s.state == 'draft').write({'state': 'paid'})

    def action_reset_draft(self):
        self.filtered(lambda s: s.state == 'paid').write({'state': 'draft'})

    def action_toggle_state(self):
        """Click on the status in the list: Draft <-> Paid."""
        for settlement in self:
            if settlement.state == 'draft':
                settlement.action_mark_paid()
            else:
                settlement.action_reset_draft()

    def get_print_filename(self):
        """Driver name + ISO week number of the payment date, e.g. 'John Doe_W50'."""
        self.ensure_one()
        driver = re.sub(r'[\\/:*?"<>|]+', '-', self.driver_id.name or 'Driver').strip()
        week = self.payment_date.isocalendar()[1] if self.payment_date else 0
        return '%s_W%02d' % (driver, week)

    @api.depends('line_ids.driver_pay', 'line_ids.advance_payment',
                 'settlement_fee', 'company_fee_percent', 'currency_id')
    def _compute_amounts(self):
        for settlement in self:
            currency = settlement.currency_id
            settlement.total_payments = sum(settlement.line_ids.mapped('driver_pay'))
            settlement.total_advances = sum(settlement.line_ids.mapped('advance_payment'))
            settlement.payment_balance = settlement.total_payments - settlement.total_advances
            # A deduction can never be negative, even if advances exceed payments
            settlement.company_fee = currency.round(
                max(settlement.payment_balance, 0.0) * settlement.company_fee_percent / 100)
            settlement.total_deductions = settlement.settlement_fee + settlement.company_fee
            settlement.net_amount = settlement.payment_balance - settlement.total_deductions

    @api.depends('driver_id', 'payment_date', 'net_amount')
    def _compute_ytd_net(self):
        for settlement in self:
            if not settlement.driver_id or not settlement.payment_date:
                settlement.ytd_net = settlement.net_amount
                continue
            previous = self.search([
                ('driver_id', '=', settlement.driver_id.id),
                ('payment_date', '>=', settlement.payment_date.replace(month=1, day=1)),
                ('payment_date', '<=', settlement.payment_date),
                ('id', '!=', settlement._origin.id),
            ])
            settlement.ytd_net = sum(previous.mapped('net_amount')) + settlement.net_amount


class GestionSettlementLine(models.Model):
    _name = 'gestion.settlement.line'
    _description = 'Gestion Settlement Line'

    settlement_id = fields.Many2one('gestion.settlement', string='Settlement',
                                    required=True, ondelete='cascade')
    currency_id = fields.Many2one(related='settlement_id.currency_id')
    load_number = fields.Char(string='Load No.', required=True)
    pickup_location = fields.Char(string='P/U')
    pickup_date = fields.Date(string='P/U Date')
    delivery_location = fields.Char(string='D/L')
    delivery_date = fields.Date(string='D/L Date')
    payment_type = fields.Selection([
        ('percentage', 'Percentage'),
        ('flat', 'Flat Rate'),
    ], string='Payment Type', default='percentage', required=True)
    hauling_fee = fields.Monetary(string='Hauling Fee')
    percentage = fields.Float(string='Percentage (%)', default=100.0)
    driver_pay = fields.Monetary(string='Driver Pay', compute='_compute_driver_pay',
                                 store=True, readonly=False)
    advance_payment = fields.Monetary(string='Advance Payments')

    _sql_constraints = [
        ('hauling_fee_positive', 'CHECK(hauling_fee >= 0)', 'The hauling fee cannot be negative.'),
        ('advance_payment_positive', 'CHECK(advance_payment >= 0)',
         'The advance payment cannot be negative.'),
        ('percentage_range', 'CHECK(percentage >= 0 AND percentage <= 100)',
         'The percentage must be between 0 and 100%.'),
    ]

    def _check_settlement_draft(self, settlements):
        if any(s.state == 'paid' for s in settlements):
            raise UserError(_('The lines of a paid settlement cannot be modified. Click its status to set it back to Draft first.'))

    @api.model_create_multi
    def create(self, vals_list):
        settlement_ids = [vals['settlement_id'] for vals in vals_list if vals.get('settlement_id')]
        self._check_settlement_draft(self.env['gestion.settlement'].browse(settlement_ids))
        return super().create(vals_list)

    def write(self, vals):
        self._check_settlement_draft(self.settlement_id)
        if vals.get('settlement_id'):
            self._check_settlement_draft(self.env['gestion.settlement'].browse(vals['settlement_id']))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_paid(self):
        self._check_settlement_draft(self.settlement_id)

    @api.depends('payment_type', 'hauling_fee', 'percentage', 'currency_id')
    def _compute_driver_pay(self):
        for line in self:
            # Without a hauling fee, keep the driver pay typed in by hand
            if not line.hauling_fee:
                line.driver_pay = line.driver_pay
            elif line.payment_type == 'percentage':
                line.driver_pay = line.currency_id.round(line.hauling_fee * line.percentage / 100)
            else:
                line.driver_pay = line.hauling_fee
