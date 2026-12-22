// Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt
frappe.ui.form.on("Attendance Request", {
	refresh(frm) {
		frm.trigger("add_cancellation_buttons");
		frm.trigger("add_reopen_button");
		frm.trigger("show_attendance_warnings");
	},

	show_attendance_warnings(frm) {
		if (!frm.is_new() && frm.doc.docstatus === 0) {
			frm.dashboard.clear_headline();

			frm.call("get_attendance_warnings").then((r) => {
				if (r.message?.length) {
					frm.dashboard.reset();
					frm.dashboard.add_section(
						frappe.render_template("attendance_warnings", {
							warnings: r.message || [],
						}),
						__("Attendance Warnings"),
					);
					frm.dashboard.show();
				}
			});
		}
	},

	employee(frm) {
		if (frm.doc.employee && frm.doc.from_date && !frm.doc.shift) {
			frm.trigger("set_employee_shift");
		}
	},

	from_date(frm) {
		if (frm.doc.employee && frm.doc.from_date && !frm.doc.shift) {
			frm.trigger("set_employee_shift");
		}
	},

	set_employee_shift(frm) {
		if (!frm.doc.employee || !frm.doc.from_date) return;

		frappe.call({
			method: "hrms.hr.doctype.attendance.attendance.get_employee_shift",
			args: {
				employee: frm.doc.employee,
				for_date: frm.doc.from_date,
				consider_default_shift: true,
			},
			callback(r) {
				if (r.message && !frm.doc.shift) {
					frm.set_value("shift", r.message);
				}
			},
		});
	},

	add_reopen_button(frm) {
		if (frm.doc.docstatus !== 2 || !frappe.perm.has_perm(frm.doctype, 0, "cancel")) return;

		frm.add_custom_button(__("Re-open"), () =>
			frappe.prompt(
				{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
				(values) =>
					frappe
						.call({
							method: "hrms.hr.doctype.attendance_request.attendance_request.reopen_request",
							args: { name: frm.doc.name, reason: values.reason },
							freeze: true,
						})
						.then(() => frm.reload_doc()),
				__("Re-open this request"),
				__("Re-open"),
			),
		);
	},

	add_cancellation_buttons(frm) {
		if (frm.doc.docstatus !== 1) return;

		const method = "hrms.hr.doctype.attendance_request.attendance_request.";
		const call = (name, args) =>
			frappe
				.call({ method: method + name, args: { name: frm.doc.name, ...args }, freeze: true })
				.then(() => frm.reload_doc());
		const can_decide = frappe.perm.has_perm(frm.doctype, 0, "cancel");

		if (frm.doc.cancellation_status === "Pending") {
			frm.dashboard.set_headline(
				__("Cancellation requested: {0}", [frappe.utils.escape_html(frm.doc.cancellation_reason)]),
				"orange",
			);
			if (!can_decide) return;
			frm.add_custom_button(__("Approve Cancellation"), () =>
				frappe.confirm(__("Cancel this request and undo its attendance changes?"), () =>
					call("respond_to_cancellation", { approve: 1 }),
				),
			);
			frm.add_custom_button(__("Reject Cancellation"), () =>
				frappe.confirm(__("Keep this request as it is?"), () =>
					call("respond_to_cancellation", { approve: 0 }),
				),
			);
		} else if (!can_decide) {
			frm.add_custom_button(__("Request Cancellation"), () =>
				frappe.prompt(
					{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
					(values) => call("request_cancellation", values),
					__("Request Cancellation"),
					__("Send"),
				),
			);
		}
	},
});
