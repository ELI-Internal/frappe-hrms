# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, cint, get_link_to_form, getdate

import hrms
from hrms.hr.doctype.shift_assignment.shift_assignment import has_overlapping_timings
from hrms.hr.utils import share_doc_with_approver, validate_active_employee
from hrms.mixins.pwa_notifications import PWANotificationsMixin


class OverlappingShiftRequestError(frappe.ValidationError):
	pass


class ShiftRequest(Document, PWANotificationsMixin):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		amended_from: DF.Link | None
		approver: DF.Link
		company: DF.Link
		department: DF.Link | None
		employee: DF.Link
		employee_name: DF.Data | None
		from_date: DF.Date
		previous_shifts: DF.LongText | None
		shift_type: DF.Link
		status: DF.Literal["Draft", "Approved", "Rejected"]
		to_date: DF.Date | None
	# end: auto-generated types

	def validate(self):
		validate_active_employee(self.employee)
		self.validate_from_to_dates("from_date", "to_date")
		self.validate_overlapping_shift_requests()
		self.validate_approver()
		self.validate_default_shift()
		self.validate_status_change()

	def on_update(self):
		share_doc_with_approver(self, self.approver)
		self.notify_approval_status()
		self.publish_update()

	def after_delete(self):
		self.publish_update()

	def publish_update(self):
		employee_user = frappe.db.get_value("Employee", self.employee, "user_id", cache=True)
		hrms.refetch_resource("hrms:my_shift_requests", employee_user)
		hrms.refetch_resource("hrms:team_shift_requests")

	def after_insert(self):
		self.notify_approver()

	def on_submit(self):
		if self.status not in ["Approved", "Rejected"]:
			frappe.throw(_("Only Shift Request with status 'Approved' and 'Rejected' can be submitted"))
		if self.status == "Approved":
			self.replace_current_shifts()

			assignment_doc = frappe.new_doc("Shift Assignment")
			assignment_doc.company = self.company
			assignment_doc.shift_type = self.shift_type
			assignment_doc.employee = self.employee
			assignment_doc.start_date = self.from_date
			if self.to_date:
				assignment_doc.end_date = self.to_date
			assignment_doc.shift_request = self.name
			assignment_doc.flags.ignore_permissions = 1
			assignment_doc.insert()
			assignment_doc.submit()

			frappe.msgprint(
				_("Shift Assignment: {0} created for Employee: {1}").format(
					frappe.bold(assignment_doc.name), frappe.bold(self.employee)
				)
			)

	def on_cancel(self):
		shift_assignment_list = frappe.db.get_all(
			"Shift Assignment", {"employee": self.employee, "shift_request": self.name, "docstatus": 1}
		)
		if shift_assignment_list:
			for shift in shift_assignment_list:
				shift_assignment_doc = frappe.get_doc("Shift Assignment", shift["name"])
				shift_assignment_doc.cancel()

		self.restore_previous_shifts()

	def replace_current_shifts(self):
		"""Ends the shifts that clash with the requested one. A temporary request resumes them afterwards."""
		from_date, to_date = getdate(self.from_date), getdate(self.to_date) if self.to_date else None
		multiple_allowed = cint(frappe.db.get_single_value("HR Settings", "allow_multiple_shift_assignments"))
		previous = {"ended": [], "cancelled": [], "resumed": [], "schedules": []}

		assignments = frappe.get_all(
			"Shift Assignment",
			filters={"employee": self.employee, "docstatus": 1, "status": "Active"},
			or_filters=[["end_date", ">=", from_date], ["end_date", "is", "not set"]],
			pluck="name",
			order_by="start_date",
		)

		for name in assignments:
			doc = frappe.get_doc("Shift Assignment", name)
			if to_date and getdate(doc.start_date) > to_date:
				continue
			if multiple_allowed and not has_overlapping_timings(self.shift_type, doc.shift_type):
				continue

			doc.flags.ignore_permissions = True
			end_date = getdate(doc.end_date) if doc.end_date else None
			resumes = to_date and (not end_date or end_date > to_date)

			if getdate(doc.start_date) < from_date:
				previous["ended"].append([doc.name, str(end_date) if end_date else None])
				doc.end_date = add_days(from_date, -1)
				doc.save()
			else:
				previous["cancelled"].append(doc.name)
				doc.cancel()

			if resumes:
				resume = copy_assignment(doc, max(add_days(to_date, 1), getdate(doc.start_date)), end_date)
				previous["resumed"].append(resume)
			elif not to_date and doc.shift_schedule_assignment:
				# else the background job keeps creating the old shift
				if frappe.db.get_value("Shift Schedule Assignment", doc.shift_schedule_assignment, "enabled"):
					frappe.db.set_value("Shift Schedule Assignment", doc.shift_schedule_assignment, "enabled", 0)
					previous["schedules"].append(doc.shift_schedule_assignment)

		self.db_set("previous_shifts", frappe.as_json(previous), update_modified=False)

	def restore_previous_shifts(self):
		if not self.previous_shifts:
			return

		previous = frappe.parse_json(self.previous_shifts)
		for name in previous["resumed"]:
			doc = frappe.get_doc("Shift Assignment", name)
			if doc.docstatus == 1:
				doc.flags.ignore_permissions = True
				doc.cancel()

		for name, end_date in previous["ended"]:
			doc = frappe.get_doc("Shift Assignment", name)
			if doc.docstatus == 1:
				doc.flags.ignore_permissions = True
				doc.end_date = end_date
				doc.status = "Active"
				doc.save()

		for name in previous["cancelled"]:
			doc = frappe.get_doc("Shift Assignment", name)
			copy_assignment(doc, doc.start_date, doc.end_date)

		for name in previous["schedules"]:
			frappe.db.set_value("Shift Schedule Assignment", name, "enabled", 1)

	def on_discard(self):
		self.db_set("status", "Cancelled")

	def validate_default_shift(self):
		default_shift = frappe.get_value("Employee", self.employee, "default_shift")
		if self.shift_type == default_shift:
			frappe.throw(
				_("You can not request for your Default Shift: {0}").format(frappe.bold(self.shift_type))
			)

	def validate_approver(self):
		department = frappe.get_value("Employee", self.employee, "department")
		shift_approver = frappe.get_value("Employee", self.employee, "shift_request_approver")
		dept_approver = frappe.qb.DocType("Department Approver")
		approvers = (
			frappe.qb.from_(dept_approver)
			.select(dept_approver.approver)
			.where(
				(dept_approver.parent == department) & (dept_approver.parentfield == "shift_request_approver")
			)
			.run()
		)
		approvers = [approver[0] for approver in approvers]
		approvers.append(shift_approver)
		if self.approver not in approvers:
			frappe.throw(_("Only Approvers can Approve this Request."))

	def validate_overlapping_shift_requests(self):
		overlapping_dates = self.get_overlapping_dates()
		if len(overlapping_dates):
			# if dates are overlapping, check if timings are overlapping, else allow
			for d in overlapping_dates:
				if has_overlapping_timings(self.shift_type, d.shift_type):
					self.throw_overlap_error(d)

	def get_overlapping_dates(self):
		if not self.name:
			self.name = "New Shift Request"

		shift = frappe.qb.DocType("Shift Request")
		query = (
			frappe.qb.from_(shift)
			.select(shift.name, shift.shift_type, shift.docstatus)
			.where(
				(shift.employee == self.employee)
				& (shift.docstatus < 2)
				& (shift.name != self.name)
				& ((shift.to_date >= self.from_date) | (shift.to_date.isnull()))
			)
		)

		if self.to_date:
			query = query.where(shift.from_date <= self.to_date)

		return [d for d in query.run(as_dict=True) if d.docstatus == 0 or not self.can_replace(d)]

	def can_replace(self, request: dict) -> bool:
		"""Whether an already approved request can be followed by this one: it has ended by then,
		or it is an ongoing change to another shift that started earlier."""
		assignments = frappe.get_all(
			"Shift Assignment",
			filters={"shift_request": request.name, "docstatus": 1},
			fields=["start_date", "end_date"],
		)
		if not assignments:
			return False

		from_date = getdate(self.from_date)
		current = [d for d in assignments if not d.end_date or getdate(d.end_date) >= from_date]
		return all(
			not d.end_date and getdate(d.start_date) < from_date and request.shift_type != self.shift_type
			for d in current
		)

	def throw_overlap_error(self, shift_details):
		shift_details = frappe._dict(shift_details)
		msg = _(
			"Employee {0} has already applied for Shift {1}: {2} that overlaps within this period"
		).format(
			frappe.bold(self.employee),
			frappe.bold(shift_details.shift_type),
			get_link_to_form("Shift Request", shift_details.name),
		)

		frappe.throw(msg, title=_("Overlapping Shift Requests"), exc=OverlappingShiftRequestError)

	def validate_status_change(self):
		if frappe.has_permission("Shift Request", "submit", self):
			return

		if self.status != "Draft":
			frappe.throw(
				_("You do not have permission to change the Status of a Shift Request."),
				frappe.PermissionError,
			)


def copy_assignment(source, start_date, end_date) -> str:
	doc = frappe.copy_doc(source)
	doc.update({"start_date": start_date, "end_date": end_date, "status": "Active", "amended_from": None})
	doc.flags.ignore_permissions = True
	doc.insert()
	doc.submit()
	return doc.name
