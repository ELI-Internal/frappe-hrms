// Copyright (c) 2024, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Overtime Slip", {
	refresh: async (frm) => {
		if (frm.doc.docstatus === 0) {
			frm.add_custom_button(__("Fetch Overtime Details"), () => {
				if (!frm.doc.employee || !frm.doc.posting_date || !frm.doc.company) {
					frappe.msgprint({
						title: __("Missing Fields"),
						message: __(
							"Please fill in Employee, Posting Date, and Company before fetching overtime details.",
						),
						indicator: "orange",
					});
				} else {
					frm.events.get_emp_details_and_overtime_duration(frm);
				}
			});
		}
	},

	employee(frm) {
		frm.events.set_frequency_and_dates(frm);
	},
	posting_date(frm) {
		frm.events.set_frequency_and_dates(frm);
	},
	set_frequency_and_dates: function (frm) {
		if (frm.doc.employee && frm.doc.posting_date) {
			return frappe.call({
				method: "get_frequency_and_dates",
				doc: frm.doc,
				callback: function () {
					frm.refresh();
				},
			});
		}
	},
	get_emp_details_and_overtime_duration: function (frm) {
		if (frm.doc.employee) {
			return frappe.call({
				method: "get_emp_and_overtime_details",
				doc: frm.doc,
				callback: function () {
					frm.refresh();
				},
			});
		}
	},
});

frappe.ui.form.on("Overtime Details", {
	date: async (frm, cdt, cdn) => {
		const row = locals[cdt][cdn];
		if (!frm.doc.employee || !row.date) return;

		const { message } = await frappe.call({
			method: "hrms.hr.doctype.overtime_slip.overtime_slip.get_overtime_for_date",
			args: { employee: frm.doc.employee, date: row.date },
		});

		// clear the previous date's values when the new date has no overtime
		await frappe.model.set_value(cdt, cdn, {
			reference_document: message.reference_document || null,
			overtime_type: message.overtime_type || null,
			overtime_duration: message.overtime_duration || 0,
			standard_working_hours: message.standard_working_hours || 0,
			maximum_overtime_hours_allowed: message.maximum_overtime_hours_allowed || 0,
		});

		if (!message.reference_document) {
			frappe.show_alert({ message: __("No extra hours found on this date"), indicator: "orange" });
		}
	},
});
