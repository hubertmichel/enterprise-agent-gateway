using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

var builder = WebApplication.CreateBuilder(args);
var secret = builder.Configuration["BackendSecret"];
if (string.IsNullOrWhiteSpace(secret) || secret.Length < 32)
    throw new InvalidOperationException("BackendSecret must contain at least 32 characters.");
var expected = Encoding.UTF8.GetBytes(secret);
var data = JsonSerializer.Deserialize<Dataset>(File.ReadAllText(Path.Combine(builder.Environment.ContentRootPath, "data.json")), new JsonSerializerOptions(JsonSerializerDefaults.Web))
    ?? throw new InvalidOperationException("Dataset missing");
var app = builder.Build();
app.Use(async (context, next) => {
    if (context.Request.Path == "/health") { await next(); return; }
    var supplied = Encoding.UTF8.GetBytes(context.Request.Headers["X-Backend-Key"].ToString());
    if (!CryptographicOperations.FixedTimeEquals(expected, supplied)) {
        context.Response.StatusCode = 401;
        await context.Response.WriteAsJsonAsync(new { error = "Unauthorized" });
        return;
    }
    context.Response.Headers.CacheControl = "no-store";
    await next();
});
app.MapGet("/health", () => Results.Ok(new { status = "ok" }));
app.MapGet("/customers", (string? q) => Results.Ok(data.Customers.Where(c => string.IsNullOrWhiteSpace(q) || c.Name.Contains(q, StringComparison.OrdinalIgnoreCase)).ToArray()));
app.MapGet("/customers/{id}", (string id) => data.Customers.FirstOrDefault(c => c.Id == id) is Customer c ? Results.Ok(c) : Results.NotFound(new { error = "Customer not found" }));
app.MapGet("/customers/{id}/orders", (string id) => data.Customers.Any(c => c.Id == id) ? Results.Ok(data.Orders.Where(o => o.CustomerId == id).ToArray()) : Results.NotFound(new { error = "Customer not found" }));
app.MapGet("/orders/delayed", () => Results.Ok(data.Orders.Where(o => o.Status == "delayed").ToArray()));
app.MapGet("/customers/{id}/revenue", (string id) => data.Customers.FirstOrDefault(c => c.Id == id) is Customer c ? Results.Ok(new { customerId = c.Id, year = data.Year, currency = "EUR", revenue = c.Revenue }) : Results.NotFound(new { error = "Customer not found" }));
app.MapGet("/products/stock", (bool? outOfStock) => Results.Ok(data.Products.Where(p => outOfStock is null || (p.Stock == 0) == outOfStock).ToArray()));
app.MapGet("/invoices/unpaid", (string? customerId) => customerId is not null && !data.Customers.Any(c => c.Id == customerId) ? Results.NotFound(new { error = "Customer not found" }) : Results.Ok(data.Invoices.Where(i => i.Status == "unpaid" && (customerId is null || i.CustomerId == customerId)).ToArray()));
app.Run();
record Dataset(int Year, Customer[] Customers, Order[] Orders, Product[] Products, Invoice[] Invoices);
record Customer(string Id, string Name, string Segment, decimal Revenue);
record Order(string Id, string CustomerId, string Status, string ExpectedDelivery, decimal Amount, string Currency);
record Product(string Id, string Name, int Stock);
record Invoice(string Id, string CustomerId, string Status, string DueDate, decimal Amount, string Currency);
