from odoo import models, fields, api, _
from odoo.exceptions import ValidationError
from odoo.exceptions import UserError

class MarketAnalysis(models.Model):
    _name = 'custom.market.analysis'
    _description = 'Market Analysis'
    _inherit = ["mail.thread", "mail.activity.mixin", "analytic.mixin"]
    _rec_name = 'marketing_reference'

    name = fields.Char(string="Market Analysis Name")
    marketing_reference = fields.Char(string='REFERENCE', required=True, copy=False, readonly=True, default=lambda self: _("New"))
    purchase_request_id = fields.Many2one('purchase.request.initial', string="Purchase Request", readonly=True)
    requested_by = fields.Many2one('res.users', string='Requested By', default=lambda self: self.env.user , tracking=True)
    approved_by = fields.Many2one('res.users', string='Approved By' , tracking=True)
    request_date = fields.Date(string='Request Date', default=fields.Date.today , tracking=True)
    line_ids = fields.One2many('custom.market.analysis.line', 'request_id', string='Products')
    order_id = fields.Many2one('purchase.order', string='Order Reference', ondelete='cascade')
    po_count = fields.Integer(string=".", compute='_compute_po_count')
    show_create_po_button = fields.Boolean(string="Show Create PO Button", default=True)
    # total_amount = fields.Float(string='Total Amount', compute='_compute_total_amount', store=True)
    winner_detail_ids = fields.One2many(
        'market_analysis.winner.detail', 'purchase_request_id', string="Winner Details", compute="_compute_winner_details", store=True
    )
    
    po_ids = fields.One2many('purchase.order', 'market_analysis_request_id', string='POs')
    market_analysis_po_created = fields.Boolean(string="PO Created", default=False)




    state = fields.Selection([
        ('draft', 'Draft'),
        ('request', 'Request'),
        ('verify', 'Verified'),
        ('cancelled', 'Cancelled'),
    ], default='draft', string='Status', tracking=True)

    def action_request(self):
        self.state = 'request'

    def action_verify(self):
        self.state = 'verify'

    def action_cancel(self):
        self.state = 'cancelled'

    def action_reset_to_draft(self):
        """ Resets the Market Analysis back to draft state and clears the winners. """
        self.ensure_one()
        
        # Reset the state to 'draft'
        self.write({'state': 'draft'})

        # Clear all winner selections in the market analysis lines
        self.line_ids.write({'winner': False})

        # Remove all winner details
        self.winner_detail_ids.unlink()




   
    @api.depends('po_ids')
    def _compute_po_count(self):
        """ Compute the count of related POs. """
        for record in self:
            record.po_count = len(record.po_ids)
    
    @api.model
    def create(self, vals):
        if vals.get('marketing_reference', _("New")) == _("New"):
            vals['marketing_reference'] = self.env['ir.sequence'].next_by_code('custom.market.analysis') or _("New")
        return super(MarketAnalysis, self).create(vals)
    
    
    

    @api.depends()
    def _compute_winner_details(self):
        for rfq in self:
            rfq.winner_detail_ids = [(5, 0, 0)]  
            for detail in self.env['market_analysis.winner.detail'].search([('purchase_request_id', '=', rfq.id)]):
                rfq.winner_detail_ids += [(4, detail.id)]
                
                
                
                
                
    def action_create_po(self):
        self.ensure_one()

        # Ensure the Market Analysis is verified before creating a PO
        if self.state != 'verify':
            raise ValidationError(_("You cannot create a PO for a Market Analysis that is not verified."))

        # Get winning lines (only products marked as "win")
        winning_lines = self.line_ids.filtered(lambda line: line.winner == 'win')

        if not winning_lines:
            raise ValidationError(_("You cannot create a PO without Mark Products."))

        # Group winning lines by vendor
        vendors = winning_lines.mapped('vendor_id')

        # Create a PO for each vendor with all their respective winning lines
        for vendor in vendors:
            # Filter the winning lines for the current vendor
            vendor_lines = winning_lines.filtered(lambda line: line.vendor_id == vendor)

            # Prepare PO values
            po_values = {
                'market_analysis_request_id': self.id,  # Link PO to Market Analysis
                'partner_id': vendor.id,  # Set vendor
                'purchase_type': 'market_analysis',
                'date_order': fields.Date.today(),
                'order_line': [(0, 0, {
                    'product_id': line.product_id.id,
                    'product_qty': line.quantity,
                    'price_unit': line.price_unit,
                    'name': line.product_id.name or '',
                    'date_planned': fields.Date.today(),
                }) for line in vendor_lines],
                'market_analysis_reference': self.marketing_reference,  # Correct field reference
            }

            # Create the Purchase Order
            po = self.env['purchase.order'].create(po_values)

            # Update Market Analysis record
            self.market_analysis_po_created = True
            self.order_id = po.id  

        return True
    
    
    def action_view_po(self):
        """ Opens the list of related Purchase Orders. """
        self.ensure_one()

        # Check if there are any related Purchase Orders
        po_count = self.env['purchase.order'].search_count([('market_analysis_request_id', '=', self.id)])

        if po_count == 0:
            # Raise an error if no related Purchase Orders are found
            raise UserError(_("There are no Purchase Orders created yet."))

        # Return the action to view the related Purchase Orders if they exist
        return {
            'type': 'ir.actions.act_window',
            'name': _('Purchase Orders'),
            'res_model': 'purchase.order',
            'view_mode': 'tree,form',
            'domain': [('market_analysis_request_id', '=', self.id)],
            'target': 'current',
        }
    
    
    def action_compute_winner(self):
        """Automatically mark the line with the lowest unit price as the winner for each product."""
        for record in self:
            # Validate that all lines have a vendor and a valid unit price
            for line in record.line_ids:
                if not line.vendor_id:
                    raise UserError("Please enter a Supplier for each line before Mark Products.")
                if line.price_unit <= 0:
                    raise UserError("Please enter a valid unit price for each line before computing the winner.")

            product_winner_map = {}  # Dictionary to track the lowest price per product

            # Determine the lowest price per product
            for line in record.line_ids:
                product = line.product_id
                if product not in product_winner_map or line.price_unit < product_winner_map[product].price_unit:
                    product_winner_map[product] = line

            # Mark the winner lines and others as 'lost'
            for product, winning_line in product_winner_map.items():
                winning_line.action_accept()  # Mark this line as the winner
                
                # Mark all other lines for the same product as 'lost'
                record.line_ids.filtered(lambda l: l.product_id == product and l != winning_line).action_refuse()

                 # Create winner details
            self.env['market_analysis.winner.detail'].create({
                'purchase_request_id': record.id,
                'vendor_id': winning_line.vendor_id.id,  # Ensure it's a valid Many2one field
                'product_id': winning_line.product_id.id,
                'quantity': winning_line.quantity,  # Ensure this field exists in winner.detail
            })

        return True

   
          

   
    
    
   
   


class MarketAnalysisLine(models.Model):
    _name = 'custom.market.analysis.line'
    _description = 'Market Analysis Line'

    request_id = fields.Many2one('custom.market.analysis', string='Request Reference', ondelete='cascade')
    product_id = fields.Many2one('product.product', string='Product')
    uom_id = fields.Many2one('uom.uom', string='Unit of Measure', compute='_compute_uom_id', store=True, readonly=True)
    quantity = fields.Float(string='Quantity', )
    price_unit = fields.Float(string='Unit Price')
    vendor_id = fields.Many2one('res.partner', string="Supplier")
    country_id = fields.Many2one('res.country', string="Country")
    created_by = fields.Many2one('res.users', string='Created By', default=lambda self: self.env.user)
    winner = fields.Selection([('win', 'Win'), ('lost', 'Lost')], string="Winner")

    @api.depends('product_id')
    def _compute_uom_id(self):
        for rec in self:
            rec.uom_id = rec.product_id.uom_id if rec.product_id else False
            
    def action_accept(self):
        
        self.ensure_one()
        
        # Check if RFQ state is draft; if so, do not proceed
        if self.request_id.state != 'verify':
            raise ValidationError(_("You cannot accept until approved"))

        # Check for missing fields
        missing_fields = []
        for line in self.request_id.line_ids:
            if not line.vendor_id:
                missing_fields.append(f"Vendor (Product: {line.product_id.name})")
            if not line.price_unit:
                missing_fields.append(f"Unit Price (Product: {line.product_id.name})")
            

        if missing_fields:
            raise ValidationError(_("The following fields are missing for the products:\n%s" % "\n".join(missing_fields)))

        # Set current line as winner and others with same product as lost
        self.winner = 'win'
        self.sudo().search([
            ('request_id', '=', self.request_id.id),
            ('product_id', '=', self.product_id.id),
            ('id', '!=', self.id)
        ]).write({'winner': 'lost'})

    def action_refuse(self):
        """Mark this line as lost."""
        if self.request_id.state == 'draft':
            raise ValidationError(_("You cannot refuse until approved"))
        self.winner = 'lost'
    
    
    @api.constrains('winner')
    def _check_winner(self):
        
        for line in self:
            if line.winner == 'win':
                win_count = self.env['custom.market.analysis.line'].search_count([
                    ('request_id', '=', line.request_id.id),
                    ('product_id', '=', line.product_id.id),
                    ('winner', '=', 'win')
                ])
                if win_count > 1:
                    raise ValidationError(_("You cannot select more than one 'Win' for the same product in this MAR."))
                
    def unlink(self):
        for line in self:
            if line.request_id.state != 'draft':
                raise ValidationError(_("You can only delete lines when the RFQ is in draft state."))
        return super(MarketAnalysisLine, self).unlink()
            


class RFQWinnerDetail(models.Model):
    _name = 'market_analysis.winner.detail'
    _description = 'RFQ Winner Detail'

    purchase_request_id = fields.Many2one('custom.market.analysis', string="MRA", required=True)
    vendor_id = fields.Many2one('res.partner', string="Vendor")
    product_id = fields.Many2one('product.product', string="Product")
    quantity = fields.Float(string="Quantity", required=True)