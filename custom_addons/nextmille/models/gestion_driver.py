from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.mail import single_email_re


class GestionDriver(models.Model):
    _name = 'gestion.driver'
    _description = 'Gestion Driver'
    _order = 'name'

    name = fields.Char(string='Name', required=True)
    email = fields.Char(string='Email')
    phone = fields.Char(string='Phone')
    description = fields.Text(string='Description')
    active = fields.Boolean(default=True)

    @api.constrains('email')
    def _check_email(self):
        for driver in self:
            if driver.email and not single_email_re.match(driver.email.strip()):
                raise ValidationError(_('The email address "%s" is not valid.', driver.email))
